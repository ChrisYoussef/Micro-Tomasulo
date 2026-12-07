; WAW (write after write): the slow MUL.D and the fast ADD.D both write F1.
; The ADD.D finishes first; when the older MUL.D broadcasts later, F1 no longer
; points at it, so F1 keeps the ADD.D's value. Instruction 3 reads F1 and must
; get the ADD.D's result (9), never the MUL.D's (6).
; Run with F2=2, F3=3, F4=4, F5=5, F7=7 (run_tests.py sets these).

MUL.D F1, F2, F3     ; 1: F1 = 2 * 3 = 6   (overwritten: never architectural)
ADD.D F1, F4, F5     ; 2: F1 = 4 + 5 = 9   WAW on F1
ADD.D F6, F1, F7     ; 3: F6 = 9 + 7 = 16  RAW on the second write of F1
