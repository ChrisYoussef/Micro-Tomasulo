# RAW (Read After Write) Hazard Test
# Instruction 2 reads F1 written by Instruction 1
# Without forwarding: stall needed
# With Tomasulo: tag forwarding handles it

        ADD.D F1, F2, F3      # 1: F1 = F2 + F3
        SUB.D F4, F1, F5      # 2: F4 = F1 - F5  (RAW on F1)
        MUL.D F6, F1, F7      # 3: F6 = F1 * F7  (RAW on F1)
        ADD.D F8, F1, F9      # 4: F8 = F1 + F9  (RAW on F1)