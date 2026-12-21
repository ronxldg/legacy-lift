# CBACT04C case_001

CardDemo's shipped sample data (app/data/ASCII: tcatbal, cardxref, acctdata, discgrp),
loaded with `python -m legacylift.cobol_runner import-text`. Every category balance is 0 and
every account group is blank, so this case covers file handling, the xref alternate-key read
and the "DISCLOSURE GROUP RECORD MISSING -> DEFAULT" path, but not the interest arithmetic
(see case_002).
