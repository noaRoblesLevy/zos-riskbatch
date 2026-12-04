       IDENTIFICATION DIVISION.
       PROGRAM-ID. RISKVAL.
      *----------------------------------------------------------------
      * RISKVAL - VALIDEERT POSITIES VOOR DE RISK ENGINE DRAAIT.
      * LEEST PRICES (GELDIGE TICKERS) EN POSIN (POSITIES).
      * GOEDE RECORDS GAAN NAAR POSVALID, FOUTE MET REDEN NAAR POSREJ.
      * RC 0 = ALLES GELDIG
      * RC 4 = RECORDS AFGEKEURD, ENGINE REKENT MET DE GOEDE
      * RC 8 = GEEN GELDIGE POSITIES OF INVOERFOUT, ENGINE STOPT
      *----------------------------------------------------------------
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT PRICES   ASSIGN TO PRICES   FILE STATUS IS FS-PRC.
           SELECT POSIN    ASSIGN TO POSIN    FILE STATUS IS FS-IN.
           SELECT POSVALID ASSIGN TO POSVALID FILE STATUS IS FS-OK.
           SELECT POSREJ   ASSIGN TO POSREJ   FILE STATUS IS FS-REJ.
       DATA DIVISION.
       FILE SECTION.
       FD  PRICES RECORDING MODE F.
       01  PRC-REC.
           05 PRC-DATE         PIC X(8).
           05 FILLER           PIC X.
           05 PRC-TICKER       PIC X(8).
           05 FILLER           PIC X(63).
       FD  POSIN RECORDING MODE F.
       01  POS-REC.
           05 POS-KEY.
              10 POS-BOOK      PIC X(8).
              10 FILLER        PIC X.
              10 POS-TICKER    PIC X(8).
              10 FILLER        PIC X.
              10 POS-SIGN      PIC X.
              10 POS-QTY       PIC X(12).
           05 FILLER           PIC X(49).
       FD  POSVALID RECORDING MODE F.
       01  OK-REC              PIC X(80).
       FD  POSREJ RECORDING MODE F.
       01  REJ-REC.
           05 REJ-ORIG         PIC X(31).
           05 FILLER           PIC X(2).
           05 REJ-REASON       PIC X(47).
       WORKING-STORAGE SECTION.
       01  FS-PRC              PIC XX.
       01  FS-IN               PIC XX.
       01  FS-OK               PIC XX.
       01  FS-REJ              PIC XX.
       01  WS-EOF              PIC X     VALUE 'N'.
           88 END-OF-FILE                VALUE 'Y'.
       01  WS-MAX-TCK          PIC 9(3)  VALUE 50.
       01  WS-TCK-COUNT        PIC 9(3)  VALUE 0.
       01  WS-TCK-TABLE.
           05 WS-TCK           PIC X(8)  OCCURS 50 TIMES.
       01  WS-I                PIC 9(3).
       01  WS-FOUND            PIC X.
       01  WS-SEARCH           PIC X(8).
       01  WS-N-PRC            PIC 9(7)  VALUE 0.
       01  WS-N-READ           PIC 9(5)  VALUE 0.
       01  WS-N-OK             PIC 9(5)  VALUE 0.
       01  WS-N-REJ            PIC 9(5)  VALUE 0.
       01  WS-REASON           PIC X(47).
       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM LOAD-TICKERS
           PERFORM VALIDATE-POSITIONS
           DISPLAY 'RISKVAL00I TICKERS ' WS-TCK-COUNT
                   ' GELEZEN ' WS-N-READ
                   ' GELDIG ' WS-N-OK
                   ' AFGEKEURD ' WS-N-REJ
           EVALUATE TRUE
              WHEN WS-N-OK = 0
                 DISPLAY 'RISKVAL08E GEEN ENKELE GELDIGE POSITIE'
                 MOVE 8 TO RETURN-CODE
              WHEN WS-N-REJ > 0
                 MOVE 4 TO RETURN-CODE
              WHEN OTHER
                 MOVE 0 TO RETURN-CODE
           END-EVALUATE
           GOBACK.

      * TABEL MET GELDIGE TICKERS UIT PRICES OPBOUWEN.
       LOAD-TICKERS.
           OPEN INPUT PRICES
           IF FS-PRC NOT = '00'
              DISPLAY 'RISKVAL08E PRICES OPENEN MISLUKT, STATUS '
                      FS-PRC
              GO TO ABORT-RUN
           END-IF
           MOVE 'N' TO WS-EOF
           PERFORM UNTIL END-OF-FILE
              READ PRICES
                 AT END SET END-OF-FILE TO TRUE
                 NOT AT END
                    ADD 1 TO WS-N-PRC
                    MOVE PRC-TICKER TO WS-SEARCH
                    PERFORM SEARCH-TICKER
                    IF WS-FOUND = 'N'
                       PERFORM ADD-TICKER
                    END-IF
              END-READ
      * LEESFOUT: ANDERS GEEN AT END EN LUST DE PERFORM EINDELOOS
              IF FS-PRC NOT = '00' AND FS-PRC NOT = '10'
                 DISPLAY 'RISKVAL08E LEESFOUT PRICES, STATUS ' FS-PRC
                 GO TO ABORT-RUN
              END-IF
           END-PERFORM
           CLOSE PRICES
           IF WS-N-PRC = 0
              DISPLAY 'RISKVAL08E PRICES IS LEEG'
              GO TO ABORT-RUN
           END-IF.

       ADD-TICKER.
           IF WS-TCK-COUNT >= WS-MAX-TCK
              DISPLAY 'RISKVAL08E MEER DAN 50 TICKERS IN PRICES'
              GO TO ABORT-RUN
           END-IF
           ADD 1 TO WS-TCK-COUNT
           MOVE WS-SEARCH TO WS-TCK(WS-TCK-COUNT).

      * ZOEKT WS-SEARCH IN DE TABEL, ZET WS-FOUND OP Y OF N.
       SEARCH-TICKER.
           MOVE 'N' TO WS-FOUND
           PERFORM VARYING WS-I FROM 1 BY 1
                   UNTIL WS-I > WS-TCK-COUNT OR WS-FOUND = 'Y'
              IF WS-TCK(WS-I) = WS-SEARCH
                 MOVE 'Y' TO WS-FOUND
              END-IF
           END-PERFORM.

      * ELKE POSITIE CONTROLEREN EN WEGSCHRIJVEN.
       VALIDATE-POSITIONS.
           OPEN INPUT POSIN
           IF FS-IN NOT = '00'
              DISPLAY 'RISKVAL08E POSIN OPENEN MISLUKT, STATUS ' FS-IN
              GO TO ABORT-RUN
           END-IF
      * OUTPUT EERST LEEGMAKEN: NOOIT POSITIES VAN GISTEREN DOORGEVEN
           OPEN OUTPUT POSVALID POSREJ
           IF FS-OK NOT = '00' OR FS-REJ NOT = '00'
              DISPLAY 'RISKVAL08E OUTPUT OPENEN MISLUKT, STATUS '
                      FS-OK ' ' FS-REJ
              GO TO ABORT-RUN
           END-IF
           MOVE 'N' TO WS-EOF
           PERFORM UNTIL END-OF-FILE
              READ POSIN
                 AT END SET END-OF-FILE TO TRUE
                 NOT AT END
                    IF POS-REC NOT = SPACES
                       ADD 1 TO WS-N-READ
                       PERFORM CHECK-RECORD
                    END-IF
              END-READ
              IF FS-IN NOT = '00' AND FS-IN NOT = '10'
                 DISPLAY 'RISKVAL08E LEESFOUT POSIN, STATUS ' FS-IN
                 GO TO ABORT-RUN
              END-IF
           END-PERFORM
           CLOSE POSIN POSVALID POSREJ
           IF WS-N-READ = 0
              DISPLAY 'RISKVAL08E POSITION IS LEEG'
              GO TO ABORT-RUN
           END-IF.

       CHECK-RECORD.
           MOVE SPACES TO WS-REASON
           EVALUATE TRUE
              WHEN POS-BOOK = SPACES
                 MOVE 'BOOK ONTBREEKT (KOLOM 1-8)' TO WS-REASON
              WHEN POS-TICKER = SPACES
                 MOVE 'TICKER ONTBREEKT (KOLOM 10-17)' TO WS-REASON
              WHEN POS-SIGN NOT = '+' AND POS-SIGN NOT = '-'
                 MOVE 'AANTAL MOET MET + OF - BEGINNEN (KOLOM 19)'
                   TO WS-REASON
              WHEN POS-QTY IS NOT NUMERIC
                 MOVE 'AANTAL IS GEEN GETAL (KOLOM 20-31)'
                   TO WS-REASON
              WHEN OTHER
                 MOVE POS-TICKER TO WS-SEARCH
                 PERFORM SEARCH-TICKER
                 IF WS-FOUND = 'N'
                    MOVE 'TICKER ONBEKEND: GEEN KOERSEN IN PRICES'
                      TO WS-REASON
                 END-IF
           END-EVALUATE
           IF WS-REASON = SPACES
              WRITE OK-REC FROM POS-REC
              ADD 1 TO WS-N-OK
           ELSE
              MOVE SPACES TO REJ-REC
              MOVE POS-KEY TO REJ-ORIG
              MOVE WS-REASON TO REJ-REASON
              WRITE REJ-REC
              ADD 1 TO WS-N-REJ
              DISPLAY 'RISKVAL04W ' POS-KEY ' ' WS-REASON
           END-IF.

      * EINDPUNT BIJ FOUTEN, KEERT NIET TERUG: DAAROM GO TO
       ABORT-RUN.
           MOVE 8 TO RETURN-CODE
           STOP RUN.
