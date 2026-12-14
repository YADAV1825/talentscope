# TalentScope visual system

The workspace starts with one hiring question. The report reads like a research note.
Keep account controls and history in the sidebar; place scope controls beside the request.
Keep source inspection beside the report so closing the drawer restores the reading position.

`frontend/src/style.css` is the runtime source of truth.

|Token|Light|Dark|Use|
|---|---|---|---|
|paper|#fbfbf8|#1c201e|workspace and report|
|side|#f2f3ee|#161917|history, request quotation|
|surface|#ffffff|#252a27|composer, inputs, overlays|
|ink|#20241f|#f3f5ef|primary text|
|secondary|#626760|#b6bcb5|labels, notes, metadata|
|teal|#176357|#8cd6c0|interactive emphasis and evidence|
|rule|#e1e3dc|#343b36|row separation|

Newsreader marks the transition from interface controls to the client's question and findings.
Geist handles forms, labels and tabular numbers. Both are self-hosted. The original contour
illustration appears only on intake. Analytical bars use actual percentages, with a text
equivalent and a keyboard-accessible evidence action.

Use a 704px composer and 828px report measure, 9px control radius, 18px composer radius
and 180ms feedback. Below 940px navigation becomes a drawer; below 620px metrics wrap
to two columns. Respect reduced motion and print on light paper.
