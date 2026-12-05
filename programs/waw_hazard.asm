# WAW (Write After Write) Hazard Test
# Instruction 2 writes F1 written by Instruction 1
# Register renaming eliminates this hazard

        ADD.D F1, F2, F3      # 1: F1 = F2 + F3
        SUB.D F1, F4, F5      # 2: F1 = F4 - F5 (WAW on F1)
        MUL.D F1, F6, F7      # 3: F1 = F6 * F7 (WAW on F1)