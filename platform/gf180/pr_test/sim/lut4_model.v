// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// LUT4 sim model (= bitstreams/gf180/fabric/primitives/prims.v LUT4: O = INIT[{I3,I2,I1,I0}]).
module LUT4 (output O, input I0, I1, I2, I3);
  parameter [15:0] INIT = 0;
  assign O = INIT[{I3, I2, I1, I0}];
endmodule
