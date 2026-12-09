; Branch mispredict and flush: the prediction bits start at 11 (predict taken),
; but this BNE is NOT taken (R1 == R2), so the instruction fetched at the
; target is flushed and execution continues at the next instruction.
; No initial registers needed.

ADDI R1, R0, #5      ; R1 = 5
ADDI R2, R0, #5      ; R2 = 5
BNE  R1, R2, SKIP    ; not taken -> mispredict, bits 11 -> 10
ADDI R3, R0, #1      ; correct path: R3 = 1
SKIP:
ADDI R4, R0, #2      ; R4 = 2
