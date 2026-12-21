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
