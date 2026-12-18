// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
// libc_rofs.c — newlib system calls shared by every platform and game (after doom_riscv src/riscv/libc_backend.c):
// heap between __heap_start and __heap_end, stdout / stderr to the platform console, and a read-only file system
// over files in memory (flash_file_map). Files open read-only (others: EROFS), reads copy from memory, seeks stay
// inside the file. stat knows the files and the root directory ("/", "//": Wolf3D's config directory).
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include "libc_rofs.h"

// ROFS_EVENT=1 (Wolf3D builds): the platform's rofs_event() per open and read. A compile-time switch, not a weak
// empty default: GCC 15's IPA identical-code folding crashes on that one in the Greyhound Doom fabric builds.
#if ROFS_EVENT
#define ROFS_EVENT_CALL() rofs_event()
#else
#define ROFS_EVENT_CALL() ((void)0)
#endif

// ── Open files: fd = FD_FIRST + slot; fds below FD_FIRST are stdin / stdout / stderr ──
#define FD_FIRST (STDERR_FILENO + 1)
#define FD_SLOTS 5                     // Doom keeps its WAD open, Wolf3D at most 2 (graphics + maps) + short-lived

static struct {
    const uint8_t *base;               // NULL: slot free
    uint32_t       size;
    uint32_t       pos;
} ofd[FD_SLOTS];

static int fd_slot(int fd)
{
    int s = fd - FD_FIRST;
    if (s < 0 || s >= FD_SLOTS || !ofd[s].base) {
        errno = EBADF;
        return -1;
    }
    return s;
}

int _open(const char *path, int flags, int mode)
{
    (void)mode;
    if ((flags & O_ACCMODE) != O_RDONLY) {
        errno = EROFS;
        return -1;
    }
    size_t len;
    const void *base = flash_file_map(path, &len);
    if (!base) {
        errno = ENOENT;
        return -1;
    }
    for (int s = 0; s < FD_SLOTS; s++) {
        if (ofd[s].base)
            continue;
        ofd[s].base = base;
        ofd[s].size = (uint32_t)len;
        ofd[s].pos  = 0;
        ROFS_EVENT_CALL();
        return FD_FIRST + s;
    }
    errno = EMFILE;
    return -1;
}

ssize_t _read(int fd, void *buf, size_t n)
{
    if (fd == STDIN_FILENO)
        return 0;                      // no keyboard stream: end of file
    int s = fd_slot(fd);
    if (s < 0)
        return -1;
    uint32_t left = ofd[s].size - ofd[s].pos;
    if (n > left)
        n = left;
    memcpy(buf, ofd[s].base + ofd[s].pos, n);
    ofd[s].pos += n;
    ROFS_EVENT_CALL();
    return (ssize_t)n;
}

off_t _lseek(int fd, off_t offset, int whence)
{
    int s = fd_slot(fd);
    if (s < 0)
        return -1;
    off_t from = whence == SEEK_SET ? 0 : whence == SEEK_CUR ? (off_t)ofd[s].pos
               : whence == SEEK_END ? (off_t)ofd[s].size : -1;
    if (from < 0 || from + offset < 0 || from + offset > (off_t)ofd[s].size) {
        errno = EINVAL;
        return -1;
    }
    ofd[s].pos = (uint32_t)(from + offset);
    return (off_t)ofd[s].pos;
}

int _close(int fd)
{
    if (fd >= STDIN_FILENO && fd < FD_FIRST)
        return 0;
    int s = fd_slot(fd);
    if (s < 0)
        return -1;
    ofd[s].base = NULL;
    return 0;
}

ssize_t _write(int fd, const void *buf, size_t n)
{
    if (fd != STDOUT_FILENO && fd != STDERR_FILENO) {
        errno = EBADF;
        return -1;
    }
    rofs_console_write(buf, n);
    return (ssize_t)n;
}

int _isatty(int fd)
{
    return fd >= STDIN_FILENO && fd < FD_FIRST;
}

int _fstat(int fd, struct stat *st)
{
    memset(st, 0, sizeof *st);
    if (_isatty(fd)) {
        st->st_mode = S_IFCHR;
        return 0;
    }
    int s = fd_slot(fd);
    if (s < 0)
        return -1;
    st->st_mode = S_IFREG;
    st->st_size = (off_t)ofd[s].size;
    return 0;
}

int _stat(const char *path, struct stat *st)
{
    memset(st, 0, sizeof *st);
    size_t len;
    if (flash_file_map(path, &len)) {
        st->st_mode = S_IFREG;
        st->st_size = (off_t)len;
        return 0;
    }
    if (path[0] && path[strspn(path, "/")] == '\0') {
        st->st_mode = S_IFDIR;
        return 0;
    }
    errno = ENOENT;
    return -1;
}

int access(const char *path, int mode)
{
    size_t len;
    if (mode & W_OK) {
        errno = EROFS;
        return -1;
    }
    if (!flash_file_map(path, &len)) {
        errno = ENOENT;
        return -1;
    }
    return 0;
}

int mkdir(const char *path, mode_t mode)
{
    (void)path;
    (void)mode;
    errno = EROFS;
    return -1;
}

int _getpid(void)
{
    return 1;
}

int _kill(int pid, int sig)
{
    (void)pid;
    (void)sig;
    errno = EINVAL;
    return -1;
}

// ── Heap ──
extern char __heap_start[], __heap_end[];
static char *heap_top = __heap_start;

void *_sbrk(ptrdiff_t incr)
{
    if (incr > __heap_end - heap_top || incr < __heap_start - heap_top) {
        errno = ENOMEM;
        return (void *)-1;
    }
    char *prev = heap_top;
    heap_top += incr;
    return prev;
}

int _brk(void *addr)
{
    if ((char *)addr < __heap_start || (char *)addr > __heap_end) {
        errno = ENOMEM;
        return -1;
    }
    heap_top = addr;
    return 0;
}
