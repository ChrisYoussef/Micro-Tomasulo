# WAR (Write After Read) Hazard Test
# Instruction 2 writes F1 read by Instruction 1
# Register renaming eliminates this hazard

        ADD.D F1, F2, F3      # 1: F1 = F2 + F3 (reads F2, F3)
        SUB.D F2, F4, F5      # 2: F2 = F4 - F5 (writes F2 - WAR on F2)
        MUL.D F3, F6, F7      # 3: F3 = F6 * F7 (writes F3 - WAR on F3)