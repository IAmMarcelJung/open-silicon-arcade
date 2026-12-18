// SPDX-License-Identifier: Apache-2.0
// libc_rofs.h — newlib system calls of every platform and game on a read-only file set in memory (libc_rofs.c).
// The platform provides the files, the console and the heap; exit and trap / ecall handling stay with it.
#ifndef COMMON_LIBC_ROFS_H
#define COMMON_LIBC_ROFS_H

#include <stddef.h>
#include <sys/types.h>

#ifdef __cplusplus
extern "C" {
#endif

// Platform: the file at path in memory (boot flash XIP, a linked blob, a data pack), NULL if there is none.
// Wolf3D's page manager maps VSWAP pages through it too (id_pm_flash.cpp).
const void *flash_file_map(const char *path, size_t *len);
// Platform: stdout / stderr bytes (screen console, UART, simulator char-out).
void rofs_console_write(const char *p, size_t n);
// With ROFS_EVENT=1 only: one call per file opened and per read (Wolf3D loading progress).
void rofs_event(void);
// Heap: the linker symbols __heap_start .. __heap_end.

// The system calls libc_rofs.c provides, for a platform's ecall dispatcher (newlib calls that bypassed them).
struct stat;
int _open(const char *path, int flags, int mode);
ssize_t _read(int fd, void *buf, size_t n);
ssize_t _write(int fd, const void *buf, size_t n);
int _close(int fd);
off_t _lseek(int fd, off_t offset, int whence);
int _fstat(int fd, struct stat *st);
int _getpid(void);
int _kill(int pid, int sig);
int _brk(void *addr);

#ifdef __cplusplus
}
#endif
#endif
