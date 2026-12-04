/* REXX ------------------------------------------------------------ */
/* RISK - TSO-commando voor RISKBATCH                                 */
/*   RISK                         dashboard van het laatste rapport  */
/*   RISK RUN                     RISKJOB indienen, wachten, tonen   */
/*   RISK LIMIT book maat bedrag  limiet aanpassen (VAR99 of ES975)  */
/*   RISK HELP                    deze uitleg                        */
/* Gebruik: EX 'hlq.RISK.EXEC(RISK)' 'RUN'                           */
/* ------------------------------------------------------------------ */
parse upper arg cmd rest
hlq = userid()
select
  when cmd = '' | cmd = 'SHOW' then exit show()
  when cmd = 'RUN'   then exit runjob()
  when cmd = 'LIMIT' then exit setlimit(rest)
  when cmd = 'HELP'  then exit help()
  otherwise
    say 'RISK: onbekend commando "'cmd'". Probeer: RISK HELP'
    exit 8
end

/* ------------------------------------------------------------ SHOW */
show:
  if readds(hlq'.RISK.REPORT') <> 0 then return 12
  asof = word(ln.1, words(ln.1))
  rc_rep = '?'; inp = ''; book = ''; nb = 0; nbt = 0
  do i = 1 to ln.0
    l = strip(ln.i, 'T')
    select
      when word(l, 2) = 'GROSS' then do
        book = word(l, 1); nb = nb + 1
        bk.nb = book; var.nb = ''; es.nb = ''
      end
      when word(l, 1) = 'VAR99' & word(l, 2) = 'HIST' then ,
        var.nb = word(l, 3) word(l, 4) word(l, 5)
      when word(l, 1) = 'ES975' & word(l, 2) = 'HIST' then ,
        es.nb = word(l, 3) word(l, 4) word(l, 5)
      when left(l, 16) = 'INPUT VALIDATION' then ,
        inp = word(l, 5) 'geldig,' word(l, 7) 'afgekeurd'
      when word(l, 2) = 'HIST' & datatype(word(l, 3), 'W') then do
        nbt = nbt + 1
        bt.nbt = left(word(l, 1), 8) 'HIST' right(word(l, 3), 3) ,
                 'van' word(l, 4) 'verwacht  p='word(l, 6) ,
                 ' 'word(l, 8)
      end
      when left(l, 11) = 'RETURN CODE' then rc_rep = word(l, 3)
      otherwise nop
    end
  end
  say ''
  say ' RISKBATCH  end-of-day risk   as of' asof ,
      '        RETURN CODE' rc_rep
  say ' ' || copies('=', 68)
  say ' BOOK     MAAT        VALUE       LIMIT  GEBRUIK'
  say ' ' || copies('-', 68)
  do b = 1 to nb
    call showline bk.b, 'VAR99', var.b
    call showline '',   'ES975', es.b
  end
  say ' ' || copies('-', 68)
  say ' INPUT     ' inp
  do b = 1 to nbt
    say ' BACKTEST  ' bt.b
  end
  say ''
  if rc_rep = 0 then say ' Alles in orde.'
  else do
    say ' Meldingen: zie hierboven.'
    say ' RISK LIMIT past een limiet aan, RISK RUN rekent opnieuw.'
  end
  return 0

/* een rij met een balk: gebruik van de limiet in stappen van 10% */
showline: procedure
  parse arg bkname, maat, val lim status
  if val = '' then return
  if datatype(lim, 'N') & lim > 0 then do
    pct  = trunc(100 * val / lim)
    full = min(10, pct % 10)
    bar  = '[' || copies('#', full) || copies('.', 10 - full) || ']'
    use  = right(pct'%', 5) bar status
  end
  else use = '  geen limiet  ' status
  say ' ' || left(bkname, 8) left(maat, 6) right(fmt(val), 11) ,
      right(fmt(lim), 11) ' ' use
  return

/* 52339.14 -> 52,339 */
fmt: procedure
  parse arg n
  if \datatype(n, 'N') then return '-'
  n = format(n, , 0); out = ''
  do while length(n) > 3
    out = ',' || right(n, 3) || out
    n = left(n, length(n) - 3)
  end
  return n || out

/* ------------------------------------------------------------- RUN */
runjob:
  x = outtrap('sub.')
  "SUBMIT '"hlq".RISK.JCL(RISKJOB)'"
  src = rc
  x = outtrap('OFF')
  if src <> 0 then do
    say 'RISK: SUBMIT mislukt (RC' src')'
    return 12
  end
  parse var sub.1 . 'JOB ' jobname '(' jobid ')' .
  say 'RISK: job' jobname jobid 'ingediend, even wachten...'
  /* begrensd wachten: max 18 x 5 sec, nooit een eindeloze lus */
  if syscalls('ON') > 4 then do
    say 'RISK: kan niet wachten (geen USS), toon later met RISK'
    return 0
  end
  done = 0
  do try = 1 to 18 while \done
    address syscall 'sleep 5'
    x = outtrap('st.')
    "STATUS" jobname'('jobid')'
    x = outtrap('OFF')
    if st.0 > 0 then done = pos('ON OUTPUT QUEUE', st.1) > 0
  end
  if \done then do
    say 'RISK: job nog niet klaar na 90 sec, toon later met RISK'
    return 4
  end
  return show()

/* ----------------------------------------------------------- LIMIT */
setlimit: procedure expose hlq ln.
  parse arg book maat bedrag .
  if book = '' | length(book) > 8 | wordpos(maat, 'VAR99 ES975') = 0 ,
     | \datatype(bedrag, 'N') then do
    say 'RISK: gebruik RISK LIMIT book VAR99|ES975 bedrag'
    say '      bv. RISK LIMIT MACRO VAR99 25000'
    return 8
  end
  if bedrag <= 0 | bedrag >= 1e12 then do
    say 'RISK: bedrag moet tussen 0 en 1.000.000.000.000 liggen'
    return 8
  end
  ds = hlq'.RISK.LIMITS'
  if readds(ds) <> 0 then return 12
  newrec = left(book, 8) left(maat, 5) ,
           translate(format(bedrag, 12, 2), '0', ' ')
  found = 0
  do i = 1 to ln.0
    if word(ln.i, 1) = book & word(ln.i, 2) = maat then do
      say 'RISK: oud ' strip(ln.i, 'T')
      ln.i = newrec; found = 1
    end
  end
  if \found then do
    n = ln.0 + 1; ln.n = newrec; ln.0 = n
  end
  "ALLOC FI(RISKLIM) DA('"ds"') OLD REUSE"
  if rc <> 0 then do
    say 'RISK: kan' ds 'niet exclusief openen (in gebruik?)'
    return 12
  end
  "EXECIO" ln.0 "DISKW RISKLIM (STEM ln. FINIS"
  wrc = rc
  "FREE FI(RISKLIM)"
  if wrc <> 0 then do
    say 'RISK: schrijven naar' ds 'mislukt (RC' wrc')'
    return 12
  end
  say 'RISK: nieuw' newrec
  say 'RISK: start RISK RUN om opnieuw te rekenen'
  return 0

/* ------------------------------------------------------------ HELP */
help:
  say 'RISK                          dashboard van het laatste rapport'
  say 'RISK RUN                      RISKJOB indienen, resultaat tonen'
  say 'RISK LIMIT book maat bedrag   limiet aanpassen (VAR99 of ES975)'
  say '                              bv. RISK LIMIT MACRO VAR99 25000'
  say 'Datasets:' hlq'.RISK.REPORT  .LIMITS  .POSITION  .PRICES'
  return 0

/* --------------------------------------------- dataset in ln. lezen */
/* geeft 0, of 12 als de dataset niet leesbaar of leeg is            */
readds: procedure expose ln.
  parse arg dsn
  "ALLOC FI(RISKIN) DA('"dsn"') SHR REUSE"
  if rc <> 0 then do
    say 'RISK: kan' dsn 'niet openen'
    return 12
  end
  "EXECIO * DISKR RISKIN (STEM ln. FINIS"
  xrc = rc
  "FREE FI(RISKIN)"
  if xrc <> 0 then do
    say 'RISK: lezen van' dsn 'mislukt (RC' xrc')'
    return 12
  end
  /* leeg: nooit verder verwerken (IBM-richtlijn tegen CPU-lussen) */
  if ln.0 = 0 then do
    say 'RISK:' dsn 'is leeg. Start eerst RISK RUN.'
    return 12
  end
  return 0
