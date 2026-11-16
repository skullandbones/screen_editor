package main

import (
	"os"
	"strings"
)

func renderGridCell(
	fname string,
	colWidth int,
	isSel bool,
) {
	maxTxt := colWidth - 2
	if maxTxt < 1 {
		maxTxt = 1
	}
	truncFn := fname
	if len(fname) > maxTxt {
		if strings.HasSuffix(fname, "/") {
			truncFn = fname[:maxTxt-1] + "/"
		} else {
			truncFn = fname[:maxTxt]
		}
	}
	if isSel {
		halConsoleSetAttr(attrInverse)
	}
	halConsolePuts(truncFn)
	pad := maxTxt - len(truncFn)
	for p := 0; p < pad; p++ {
		halConsolePutc(' ')
	}
	if isSel {
		halConsoleSetAttr(attrNormal)
	}
	halConsolePuts("  ")
}

func doChdir(target string) string {
	if err := os.Chdir(target); err == nil {
		if newDir, err := os.Getwd(); err == nil {
			return newDir
		}
	}
	return ""
}

func renderGridRow(
	curRow uint8,
	leftPad int,
	pageStart int,
	pageFilesCount int,
	gr int,
	numCols int,
	colWidth int,
	files []string,
	focusGrid bool,
	gridSel int,
) {
	halConsoleLocate(curRow, 1)
	halConsolePutc('~')
	for i := 0; i < leftPad; i++ {
		halConsolePutc(' ')
	}
	for gc := 0; gc < numCols; gc++ {
		idx := pageStart + gr*numCols + gc
		if idx < pageStart+pageFilesCount {
			isSel := focusGrid && (idx == gridSel)
			renderGridCell(files[idx], colWidth, isSel)
		}
	}
	halConsoleClearEol()
}
