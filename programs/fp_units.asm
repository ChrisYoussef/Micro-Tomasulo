; FP units in parallel: four independent operations (no hazards).
; Shows several stations executing at once and CDB conflicts (oldest wins).
; Set in "Initial registers": F2 = 6, F3 = 2

ADD.D F1, F2, F3     ; F1 = 6 + 2 = 8
SUB.D F4, F2, F3     ; F4 = 6 - 2 = 4
MUL.D F5, F2, F3     ; F5 = 6 * 2 = 12
DIV.D F6, F2, F3     ; F6 = 6 / 2 = 3
