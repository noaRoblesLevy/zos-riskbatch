/* REXX ------------------------------------------------------------ */
/* RISKRC - zet de return code van RISKJOB op basis van RISK.REPORT. */
/* Draait onder IRXJCL. Het rapport wordt hier dynamisch gealloceerd */
/* (BPXWDYN) en niet via een DD in de JCL: een DD reserveert de      */
/* dataset al bij de jobstart, waardoor de ENGINE-stap er niet meer   */
/* naar kan schrijven.                                                */
/* RC 0 = alles binnen limiet, 4 = limiet overschreden of geen limiet */
/* RC 12 = rapport leeg of onleesbaar                                 */
/* ------------------------------------------------------------------ */
dsn = userid()'.RISK.REPORT'
if bpxwdyn("alloc fi(rpt) da('"dsn"') shr reuse msg(wtp)") <> 0 then do
  say 'RISKRC12E kan' dsn 'niet alloceren'
  exit 12
end
"EXECIO * DISKR RPT (STEM rpt. FINIS"
xrc = rc
call bpxwdyn "free fi(rpt)"
if xrc <> 0 then do
  say 'RISKRC12E kan' dsn 'niet lezen, EXECIO RC='xrc
  exit 12
end

/* Leeg rapport: nooit verder lezen of lussen (IBM-richtlijn). */
if rpt.0 = 0 then do
  say 'RISKRC12E RISK.REPORT is leeg, engine heeft niets geschreven'
  exit 12
end

say strip(rpt.1)
alerts = 0
final  = ''
book   = ''
do i = 1 to rpt.0
  line = strip(rpt.i, 'T')
  if word(line, 2) = 'GROSS' then book = word(line, 1)
  /* backtestregels beginnen zelf met de booknaam */
  if left(line, 8) = 'BACKTEST' then book = ''
  status = word(line, words(line))
  /* NORMAL staat er ter vergelijking en telt niet mee voor de RC */
  if wordpos(status, 'BREACH NOLIMIT REJECT RED REJECTED') > 0 & ,
     wordpos('NORMAL', line) = 0 then do
    alerts = alerts + 1
    say 'RISKRC04W' left(book, 8) space(line)
  end
  if left(line, 11) = 'RETURN CODE' then final = word(line, 3)
end

if final = '' | datatype(final, 'W') = 0 then do
  say 'RISKRC12E geen geldige RETURN CODE-regel in het rapport'
  exit 12
end

if alerts = 0 then say 'RISKRC00I alle books binnen limiet'
else say 'RISKRC04W' alerts 'melding(en), zie RISK.REPORT'
exit final
