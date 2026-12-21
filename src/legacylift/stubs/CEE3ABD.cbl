      *****************************************************************
      * Stub for Language Environment's CEE3ABD (request abend).
      * On z/OS this ends the job step with user abend U<abcode>.
      * Here: report the abend code on stderr and stop the run unit
      * with return code 16, so golden tests capture "abended" as a
      * fixed, deterministic return code. The abend code itself is in
      * stderr, which cobol_runner records in meta.json.
      * Some CardDemo programs CALL 'CEE3ABD' with no USING, so both
      * arguments are optional: a missing code is reported as U0000.
      *****************************************************************
       IDENTIFICATION DIVISION.
       PROGRAM-ID. CEE3ABD.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-ABCODE-DISP          PIC 9(4) VALUE 0.
       LINKAGE SECTION.
       01  LS-ABCODE               PIC S9(9) BINARY.
       01  LS-TIMING               PIC S9(9) BINARY.
       PROCEDURE DIVISION USING LS-ABCODE LS-TIMING.
           IF ADDRESS OF LS-ABCODE NOT = NULL
               MOVE LS-ABCODE TO WS-ABCODE-DISP
           END-IF
           DISPLAY 'CEE3ABD STUB: ABEND U' WS-ABCODE-DISP UPON SYSERR
           MOVE 16 TO RETURN-CODE
           STOP RUN.
