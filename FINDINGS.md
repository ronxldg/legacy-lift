# Findings in the CardDemo source

Behavior the golden-master captures surfaced. The goldens record what the COBOL actually does;
a migration must reproduce these exactly unless a fix is agreed and the goldens re-baselined.

## CBACT04C: the last account's interest is never posted

`PROCEDURE DIVISION`, main loop (CardDemo 59cc6c2, lines 188-221):

    PERFORM UNTIL END-OF-FILE = 'Y'
        IF  END-OF-FILE = 'N'
            PERFORM 1000-TCATBALF-GET-NEXT
            IF  END-OF-FILE = 'N'
                ...                       (account change -> 1050-UPDATE-ACCOUNT for the previous one)
            END-IF
        ELSE
             PERFORM 1050-UPDATE-ACCOUNT   (meant for the last account)
        END-IF
    END-PERFORM

`PERFORM UNTIL` tests before each pass, so the body never runs with END-OF-FILE = 'Y' and the
ELSE is dead code. For the last account in TCATBAL order: interest transactions **are** written
to TRANSACT, but ACCT-CURR-BAL is not increased and the cycle credit/debit are not reset.

Evidence: `tests/golden/CBACT04C/case_002` (account 50: 6 transactions totalling 20,833,411.96
written; balance stays 492.00, cycle credit/debit stay 350.25 / 150.50). Invisible in the
shipped sample data (`case_001`) because every balance there is 0.

## CBACT04C: TRAN-DESC is padded with LOW-VALUES

The interest transaction's description is built with STRING into a field that was never
initialised, so bytes after "Int. for a/c NNNNNNNNNNN" are X'00', not spaces. Byte-exact output
means the migration must write NULs there too.

Caveat: LOW-VALUES here is how GnuCOBOL initialises WORKING-STORAGE items without a VALUE. On
z/OS those bytes depend on compiler and runtime options, so check them against a real mainframe
file before relying on them. The same applies to the FILLER bytes described for CBTRN02C below.

## CBTRN02C: refunds use up credit instead of freeing it

`1500-B-LOOKUP-ACCT` computes

    WS-TEMP-BAL = ACCT-CURR-CYC-CREDIT - ACCT-CURR-CYC-DEBIT + DALYTRAN-AMT

but `2800-UPDATE-ACCOUNT-REC` adds refunds (negative amounts) to ACCT-CURR-CYC-DEBIT, so that
field is negative and subtracting it *raises* the balance checked against the limit.

Evidence: `case_002`, account 3 (limit 1,000.00): after a 600.00 refund, a 500.00 purchase is
rejected with reason 102. In the shipped sample data (`case_001`), 17 of the 38 rejected
purchases, worth 11,645.94, would have been accepted had refunds freed credit (recomputed in
Python; accepting them would in turn reject 2 others). We read this as a bug, but it could be a
deliberate rule: ask the business owner before changing it.

## CBTRN02C: a duplicate transaction ID posts money without a transaction

`2000-POST-TRANSACTION` updates the category balance, then the account, then writes TRANFILE. If
the ID already exists, the write fails with status 22 and the program abends (rc 16) with both
balances already changed and nothing rolled back. Evidence: `case_004`, account 3.

## CBTRN02C: smaller quirks the goldens record

- Over limit and expired together: reason 103 overwrites 102, so only the expiry is reported.
- WS-TEMP-BAL is S9(09)V99 but the account fields are S9(10)V99. A cycle balance of
  1,000,000,000.00 loses its top digit and passes a limit of 1.00 (`case_005`, account 1).
- INITIALIZE skips FILLER, so a new category record inherits the FILLER of the last one read
  (`case_007`).

# Migration results

Sonnet 5.5, one run each. "Unseen" cases were captured after the agent's first attempt.

| Program | First attempt: visible | First attempt: unseen | After fix run | Turns | Cost |
|---|---|---|---|---|---|
| CBACT04C | 3 / 3 | 7 / 8 | 11 / 11 | 18 + 9 | $0.35 + $0.08 |
| CBTRN02C | 3 / 3 | 6 / 8 | 11 / 11 | 16 + 12 | $0.35 + $0.10 |

Of the two CBTRN02C misses, one was the agent's (initial FILLER bytes, `case_007`) and one was
ours: `legacylift.copybook.decode_zoned` turned a stored -0.00 into +0.00 (`case_005`).
CBTRN02C was migrated with CBACT04C's finished code in the repo to learn from.
