# Sample loop from spec - matrix multiply inner loop
# F0 = 0.0 (constant)
# F1 = accumulator
# F2 = A[i][k]
# F3 = B[k][j]
# R1 = base address of A
# R2 = base address of B
# R3 = index k
# R4 = limit (N)

        ADDI R1, ZERO, 0x1000    # Base address of matrix A
        ADDI R2, ZERO, 0x2000    # Base address of matrix B
        ADDI R3, ZERO, 0         # k = 0
        ADDI R4, ZERO, 100       # N = 100
        ADD.D F1, F0, F0         # F1 = 0.0 (accumulator)

LOOP:   L.D F2, 0(R1)            # Load A[i][k]
        L.D F3, 0(R2)            # Load B[k][j]
        MUL.D F4, F2, F3         # F4 = A[i][k] * B[k][j]
        ADD.D F1, F1, F4         # Accumulate
        ADDI R1, R1, 8           # Next element in A (8 bytes per double)
        ADDI R2, R2, 8           # Next element in B
        ADDI R3, R3, 1           # k++
        BNE R3, R4, LOOP         # Branch if k != N
        
        S.D F1, 0(R5)            # Store result