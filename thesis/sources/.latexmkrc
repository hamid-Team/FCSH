# Full source appendix: ~1500 lines of verbatim code exceeds pdfTeX default
# main_memory. Use lualatex, which has no such fixed limit.
$pdf_mode = 4;
$lualatex = 'lualatex -interaction=nonstopmode %O %S';
$max_repeat = 3;
