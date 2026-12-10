import sys, json
sys.path.insert(0,'.')
import compiler
T = [
 'If the number of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 15 minutes before this one is 5 or more, hold it as mule activity and keep checking the rest.',
 'Decline it as card testing and don\'t check any further rules when both the card has made at least 3 card payments in the 10 minutes before this one and the amount is 100 Taka or less.',
 'When the largest amount among earlier transfers of the same account in the 60 minutes before this event is more than 20000 Taka, hold it as a social engineering scam, and keep checking the rest.',
 'Approve it with no fraud reason when the payee is a confirmed fraudster ... ',
 'Hold it as an account takeover and keep checking the rest if either the memo contains any of these, ignoring case: "urgent", "জরুরি" or the memo is missing or null.',
 'Decline it as a dormant reactivation, freeze the account, and don\'t check any further rules when all of these hold: the customer was last active 90 days ago or more, the available balance is at least 10000 Taka, and it is not the case that the payee is new.',
 'If the customer failed to log in 3 or more times in the 30 minutes before this event and the customer\'s password was reset 20 minutes ago or less, decline it as an account takeover and freeze the account. Don\'t check any further rules.',
 'Hold it as mule activity when the number of different accounts that sent a transfer to the same payee account in the 15 minutes before this event, counting this one, is 3 or more; keep checking the rest.',
 'When the transfer was sent by RTGS and the amount is at least 100000 Taka, and the hour of the day is none of these: 9, 10, 11, hold it as an account takeover and keep checking the rest.',
 'Decline it as card testing, and don\'t check any further rules, if the number of earlier card payments of the same card in the 5 minutes before this event is 4 or more.',
 'Hold it as a social engineering scam. The customer is aged 60 or more, and the amount is at least 30000 Taka. Keep checking the rest.',
 'If the number of earlier MFS cash-outs of the same account in the 10 minutes before this one is at least 2, and the number of different agents among the earlier MFS cash-outs of the same account in the 90 minutes before this event (counting this one) is 3 or more, decline it as mule activity.',
 'Hold it as an account takeover when the customer\'s latest device change was 30 minutes ago or less and the transfer\'s memo is "Cash" — keep checking the rest.',
]
for t in T:
    r = compiler.compile_rule({"id":"X","priority":1,"enabled":True,"text":t})
    print(t[:110]); print("  ->", json.dumps(r["when"]), r["then"], r["stop"]); print()
