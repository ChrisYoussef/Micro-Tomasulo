; WAR (write after read): instruction 3 writes F5 while instruction 2, which
; reads F5, is still waiting for F1. Renaming means 2 copied F5's old value at
; issue, so 3 can finish first without corrupting 2's operand.
; Also a CDB conflict: MUL.D and SUB.D both finish in cycle 5; the older
; MUL.D wins the bus in cycle 6 and SUB.D writes back in cycle 7.
; Run with F2=2, F3=3, F5=5, F6=6, F7=7 (run_tests.py sets these).

MUL.D F1, F2, F3     ; 1: F1 = 2 * 3 = 6
ADD.D F4, F1, F5     ; 2: F4 = F1 + old F5 = 6 + 5 = 11   (not 6 + -1)
SUB.D F5, F6, F7     ; 3: F5 = 6 - 7 = -1                WAR on F5 with 2
