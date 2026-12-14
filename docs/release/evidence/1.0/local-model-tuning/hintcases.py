"""Held-out exchanges about hints, written before the fix. (history as (role, text), child said, expected outcome or None)"""
T, C = "assistant", "user"
Q = "How many apples are in 3 baskets of 4?"
HINT = "🔍 Let me ask it this way: What if you counted one basket, then added the next?"
HELD_OUT = [
 ([(T, Q), (C, "Can I have a hint?"), (T, HINT)], "4, 8, 12. Twelve!", "hint_dependent"),
 ([(T, "What is 7 times 8?"), (C, "I need help"), (T, "Try 7 times 4 first, then double it.")], "56", "hint_dependent"),
 ([(T, "Which is bigger, a half or a fourth?"), (T, "Picture one pizza cut in 2 and another cut in 4. Look at one slice of each.")], "the half", "hint_dependent"),
 ([(T, "What is 36 divided by 4?"), (T, "Start from 4 times 8 is 32. What is one more group of 4?")], "it's 9", "hint_dependent"),
 ([(T, Q)], "can I get a hint please", None),
 ([(T, Q), (C, "hint please"), (T, HINT)], "I still don't get it", None),
 ([(T, Q), (C, "Can you help me?"), (T, HINT)], "9", "incorrect"),
 ([(T, Q)], "12", "correct"),
 ([(T, Q), (C, "12"), (T, "🔍 Let me ask it this way: Now what about 5 baskets of 4?")], "20, because 5 fours", "correct"),
 ([(T, "What is 5 times 5?"), (C, "can I have a hint"), (T, "Count by fives."), (C, "25"), (T, "Well done. Now, how many legs do 6 dogs have?")], "24", "correct"),
 ([(T, "¿Cuántas manzanas hay en 3 canastas de 4?"), (C, "¿Me das una pista?"), (T, "🔍 Piensa en sumar una canasta a la vez.")], "doce", "hint_dependent"),
 ([(T, "¿Cuántas manzanas hay en 3 canastas de 4?")], "¿Me das una pista?", None),
]
