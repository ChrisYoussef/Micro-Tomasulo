; Address clashes, the pattern of Lecture 13 (Part 2) slide 26:
; four accesses with DIFFERENT base registers that all reach the SAME address.
; R1=10, R2=8, R3=6, R4=4 and the offsets make every address 24.
; Each one is NOT issued while its address clashes with an active buffer entry
; (slides 32-34): watch the Status column of the instruction queue.
; Set in "Initial registers": F1 = 11, F3 = 33

ADDI R1, R0, #10
ADDI R2, R0, #8
ADDI R3, R0, #6
ADDI R4, R0, #4
L.D  F0, 14(R1)      ; address 24: reads the old (random 1-10) value
S.D  F1, 16(R2)      ; address 24: WAR, not issued until L.D F0 has read; mem[24] = 11
L.D  F2, 18(R3)      ; address 24: RAW, not issued until S.D F1 has written; F2 = 11
S.D  F3, 20(R4)      ; address 24: WAR with L.D F2 (and WAW with S.D F1); mem[24] = 33
L.D  F4, 40(R0)      ; address 40: no clash (random 1-10)
ADDI R6, R0, #7
SW   R6, 48(R0)      ; address 48 (own block)
LW   R5, 48(R0)      ; RAW with the SW, not issued until it has written: R5 = 7
