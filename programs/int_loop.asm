; Integer loop: one branch with the loop index updated just before it
; (the course's test pattern). Adds 10 three times, then stores and reloads the sum.
; No initial registers needed.

ADDI R1, R0, #3      ; loop counter
ADDI R2, R0, #0      ; sum
LOOP:
ADDI R2, R2, #10     ; sum += 10
SUBI R1, R1, #1      ; counter -= 1
BNE  R1, R0, LOOP    ; taken twice (predicted right), exit mispredicted
SW   R2, 0(R0)       ; mem[0] = 30
LW   R5, 0(R0)       ; RAW through memory: R5 = 30
