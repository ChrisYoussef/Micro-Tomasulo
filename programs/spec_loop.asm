; Spec example (project description, page 2) - exactly as given.
; R1 walks 0, 8, 16, 24; R2 = 32, so the loop body runs 4 times.
; Loop-carried hazards: RAW L.D -> MUL.D -> ADD.D -> S.D on F0/F2,
; WAW on F2 (MUL.D and ADD.D), RAW ADDI R1 -> BNE, and the 2-bit predictor
; (starts at 11) mispredicts only the final, not-taken BNE.
; Expected timing: see CASES in run_tests.py.

ADDI R1, R0, #0
ADDI R2, R0, #32
LOOP:
L.D F0, 0(R1)
MUL.D F2, F0, F4
ADD.D F2, F2, F6
S.D F2, 0(R1)
ADDI R1, R1, #8
BNE R1, R2, LOOP
