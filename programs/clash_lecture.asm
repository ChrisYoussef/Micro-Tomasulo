; Address clashes, the Lecture 13 (Part 2) slide 26 example, plus two extras.
; R1=10, R2=8, R3=6, R4=4, so the first four accesses are ALL to address 20.
; Each one is NOT issued while its address clashes with an active buffer entry
; (slides 32-34); watch the Status column of the instruction queue.
; Set in "Initial registers": F1 = 11, F3 = 33

ADDI R1, R0, #10
ADDI R2, R0, #8
ADDI R3, R0, #6
ADDI R4, R0, #4
L.D  F0, 10(R1)      ; address 20: reads the old (random) value
S.D  F1, 12(R2)      ; address 20: WAR, waits until L.D F0 has read; mem[20] = 11
L.D  F2, 14(R3)      ; address 20: RAW, waits until S.D F1 has written; F2 = 11
S.D  F3, 16(R4)      ; address 20: WAR with L.D F2 (and WAW); mem[20] = 33
L.D  F4, 40(R0)      ; address 40: no clash (random value)
ADDI R6, R0, #7
SW   R6, 24(R0)      ; bytes 24..27 overlap S.D F3 (bytes 20..27): WAW, waits
LW   R5, 24(R0)      ; RAW with the SW: R5 = 7
