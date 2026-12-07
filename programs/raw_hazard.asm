; RAW (read after write): instructions 2, 3 and 4 all read F1 from instruction 1.
; Tomasulo: 2 and 3 wait in their stations for ADD1's tag, grab F1 when it is
; broadcast (cycle 4) and start one cycle later (5); 4 issues in cycle 4 (after
; writeback), so it reads the fresh F1 from the register file and does not wait.
; Run with F2=2, F3=3, F5=5, F7=7, F9=9 (run_tests.py sets these).

ADD.D F1, F2, F3     ; 1: F1 = 2 + 3 = 5
SUB.D F4, F1, F5     ; 2: F4 = F1 - 5 = 0     RAW on F1
MUL.D F6, F1, F7     ; 3: F6 = F1 * 7 = 35    RAW on F1
ADD.D F8, F1, F9     ; 4: F8 = F1 + 9 = 14    RAW on F1
