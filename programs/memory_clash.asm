; Address clashes through memory (Lecture 13, Part 2):
; the load must wait for the older store to the same address (RAW),
; the second store must wait for the older load of that address (WAR),
; a load of a different address does not wait.
; Set in "Initial registers": F2 = 5, F8 = 9

ADDI R1, R0, #16     ; R1 = 16
S.D  F2, 0(R1)       ; mem[16] = 5.0
L.D  F4, 0(R1)       ; RAW through memory: waits for the store, F4 = 5
L.D  F6, 8(R1)       ; address 24: no clash, F6 = random 1..10 from memory
S.D  F8, 0(R1)       ; WAR through memory: waits for the load above, mem[16] = 9.0
L.D  F10, 0(R1)      ; F10 = 9
