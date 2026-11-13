// search.go - Text search, find next, and search & replace engine.
// Part of SE.COM / Linux Native Go Profile (se-go).
// Adheres strictly to UI_UX_DESIGN.md Section 8.3 and Section 9.

package main

import (
	"fmt"
	"sync"
)

type searchState struct {
	query            string
	replaceStr       string
	caseSensitive    bool
	hadPreviousMatch bool
	mu               sync.Mutex
}

var gSearch = searchState{
	query:            "",
	replaceStr:       "",
	caseSensitive:    true,
	hadPreviousMatch: false,
}

const (
	findModeSens   = "Search Pattern: [Case Sensitive  ]"
	findModeInsens = "Search Pattern: [Case Insensitive]"
)

func findSubslice(
	haystack, needle []byte,
	startIdx int,
	caseSens bool,
) (int, bool) {
	if len(needle) == 0 || startIdx+len(needle) > len(haystack) {
		return 0, false
	}
	endLimit := len(haystack) - len(needle)
	for i := startIdx; i <= endLimit; i++ {
		matched := true
		for j := 0; j < len(needle); j++ {
			b1 := haystack[i+j]
			b2 := needle[j]
			if !caseSens {
				if b1 >= 'A' && b1 <= 'Z' {
					b1 += 32
				}
				if b2 >= 'A' && b2 <= 'Z' {
					b2 += 32
				}
			}
			if b1 != b2 {
				matched = false
				break
			}
		}
		if matched {
			return i, true
		}
	}
	return 0, false
}

func findNextFrom(
	startRow, startCol int,
	query string,
) (int, int, bool) {
	return findNextBounded(startRow, startCol, startRow, startCol, query)
}

func findNextBounded(
	startRow, startCol, stopRow, stopCol int,
	query string,
) (int, int, bool) {
	qBytes := []byte(query)
	if len(qBytes) == 0 {
		return 0, 0, false
	}

	gSearch.mu.Lock()
	caseSens := gSearch.caseSensitive
	gSearch.mu.Unlock()

	cr, _ := getCurPos()
	packLine(cr)
	tot := getTotalLines()

	for r := startRow; r < tot; r++ {
		line := getLineBytes(r)
		cStart := 0
		if r == startRow {
			cStart = startCol
		}
		if col, ok := findSubslice(line, qBytes, cStart, caseSens); ok {
			return r, col, true
		}
	}

	limit := stopRow
	if limit >= tot {
		limit = tot - 1
	}
	for r := 0; r <= limit; r++ {
		line := getLineBytes(r)
		if col, ok := findSubslice(line, qBytes, 0, caseSens); ok {
			if r < stopRow || col < stopCol {
				return r, col, true
			}
		}
	}
	return 0, 0, false
}

func jumpAndHighlightMatch(mRow, mCol, qlen int) {
	_, _, textRows := getActiveDimsWithText()
	tRows := int(textRows)

	gBuf.mu.Lock()
	gBuf.curRow = mRow
	gBuf.curCol = mCol + qlen
	if gBuf.curRow < gBuf.viewTopRow ||
		gBuf.curRow >= gBuf.viewTopRow+tRows {
		half := tRows / 2
		if mRow > half {
			gBuf.viewTopRow = mRow - half
		} else {
			gBuf.viewTopRow = 0
		}
	}
	gBuf.mu.Unlock()

	unpackLine(mRow)
	setBlockBounds(blockModeSolidified, mRow, mCol, mRow, mCol+qlen)
	vis := calcVisualCol()
	gBuf.mu.Lock()
	gBuf.targetVisCol = vis
	gBuf.mu.Unlock()
	updateHorizontalPan()
}

func drawSearchInputChars(
	row, col uint8,
	buf []byte,
	cursorPos int,
	maxVis int,
) {
	scrollOff := 0
	if cursorPos >= maxVis {
		scrollOff = cursorPos - maxVis + 1
	}
	halConsoleLocate(row, col)
	for i := 0; i < maxVis; i++ {
		idx := scrollOff + i
		if idx < len(buf) {
			halConsolePutc(buf[idx])
		} else {
			halConsolePutc(' ')
		}
	}
	curVis := cursorPos - scrollOff
	halConsoleLocate(row, col+uint8(curVis))
}

func promptSearchBox(isRep bool, initial string) (string, bool) {
	activeRows, activeCols := getActiveDims()
	width := uint8(50)
	height := uint8(7)
	flen := 28
	if isRep {
		flen = 29
	}
	top := uint8(1)
	if activeRows > height {
		top = ((activeRows - height) / 2) + 1
	}
	left := uint8(1)
	if activeCols > width {
		left = ((activeCols - width) / 2) + 1
	}
	col := left + 14
	if isRep {
		col = left + 17
	}

	halConsoleSetCursorVis(0)
	title := "Find Text"
	if isRep {
		title = "Replace Text"
	}
	modalDrawFrame(top, left, width, height, title)

	gSearch.mu.Lock()
	caseSens := gSearch.caseSensitive
	gSearch.mu.Unlock()

	var desc string
	if isRep {
		desc = "Enter replacement text to substitute for match"
	} else if caseSens {
		desc = findModeSens
	} else {
		desc = findModeInsens
	}
	modalDrawRowCentered(top+3, left, width, desc)

	buf := []byte(initial)
	if len(buf) > 63 {
		buf = buf[:63]
	}
	cursorPos := len(buf)
	initOff := 0
	if cursorPos >= flen {
		initOff = cursorPos - flen + 1
	}

	fieldBytes := make([]byte, flen)
	for i := 0; i < flen; i++ {
		idx := initOff + i
		if idx < len(buf) {
			fieldBytes[i] = buf[idx]
		} else {
			fieldBytes[i] = ' '
		}
	}

	halConsoleLocate(top+4, left)
	if isRep {
		halConsolePuts(fmt.Sprintf(
			"|  Replace with: [%s] |",
			string(fieldBytes),
		))
	} else {
		halConsolePuts(fmt.Sprintf(
			"|      Find: [%s]      |",
			string(fieldBytes),
		))
	}

	var footer string
	if isRep {
		footer = "[Enter]=Replace [Tab]=Toggle Case [ESC]=Cancel"
	} else {
		footer = "[Enter]=Find  [Tab]=Toggle Case   [ESC]=Cancel"
	}
	modalDrawRowCentered(top+5, left, width, footer)

	initVis := uint8(cursorPos - initOff)
	halConsoleLocate(top+4, col+initVis)
	halConsoleSetCursorVis(1)

	for {
		k := halKeyboardGetKey()
		if k == 0 {
			continue
		}
		if k == keyEsc {
			renderAllLines()
			return "", false
		}
		if k == keyEnter {
			return string(buf), true
		}
		if k == keyTab {
			gSearch.mu.Lock()
			gSearch.caseSensitive = !gSearch.caseSensitive
			newSens := gSearch.caseSensitive
			gSearch.mu.Unlock()

			if !isRep {
				newDesc := findModeInsens
				if newSens {
					newDesc = findModeSens
				}
				modalDrawRowCentered(
					top+3, left, width, newDesc,
				)
			}
			drawSearchInputChars(
				top+4, col, buf, cursorPos, flen,
			)
			continue
		}
		redraw := false
		if k == keyLeft {
			if cursorPos > 0 {
				cursorPos--
				redraw = true
			}
		} else if k == keyRight {
			if cursorPos < len(buf) {
				cursorPos++
				redraw = true
			}
		} else if k == keyHome || k == keyCtrlA {
			if cursorPos > 0 {
				cursorPos = 0
				redraw = true
			}
		} else if k == keyEnd || k == keyCtrlE {
			if cursorPos < len(buf) {
				cursorPos = len(buf)
				redraw = true
			}
		} else if k == keyBs || k == keyBsAlt {
			if cursorPos > 0 {
				buf = append(
					buf[:cursorPos-1],
					buf[cursorPos:]...,
				)
				cursorPos--
				redraw = true
			}
		} else if k == keyDel || k == keyCtrlD {
			if cursorPos < len(buf) {
				buf = append(
					buf[:cursorPos],
					buf[cursorPos+1:]...,
				)
				redraw = true
			}
		} else if k >= 32 && k <= 126 && len(buf) < 63 {
			buf = append(
				buf[:cursorPos],
				append([]byte{k}, buf[cursorPos:]...)...,
			)
			cursorPos++
			redraw = true
		}
		if redraw {
			drawSearchInputChars(
				top+4, col, buf, cursorPos, flen,
			)
		}
	}
}

func doCtrlFFind() bool {
	prefill := getSelectedText()
	if len(prefill) > 28 {
		prefill = prefill[:28]
	}

	entered, ok := promptSearchBox(false, prefill)
	if !ok {
		return false
	}

	var query string
	if entered == "" {
		gSearch.mu.Lock()
		query = gSearch.query
		gSearch.mu.Unlock()
	} else {
		gSearch.mu.Lock()
		gSearch.query = entered
		gSearch.hadPreviousMatch = false
		gSearch.mu.Unlock()
		query = entered
	}

	if query == "" {
		renderAllLines()
		return false
	}

	cr, cc := getCurPos()
	if mr, mc, ok := findNextFrom(cr, cc, query); ok {
		gSearch.mu.Lock()
		gSearch.hadPreviousMatch = true
		gSearch.mu.Unlock()
		jumpAndHighlightMatch(mr, mc, len(query))
		renderAllLines()
		return true
	}

	gSearch.mu.Lock()
	hadPrev := gSearch.hadPreviousMatch
	gSearch.mu.Unlock()
	if hadPrev {
		modalAlert("Search Completed", "Search completed.", "")
		return false
	}

	cancelBlock()
	renderAllLines()
	modalAlert("Pattern Not Found", "Pattern not found.", "")
	return false
}

func doCtrlNNext() {
	gSearch.mu.Lock()
	query := gSearch.query
	gSearch.mu.Unlock()

	if query == "" {
		doCtrlFFind()
		return
	}

	cr, cc := getCurPos()
	startCol, stopRow, stopCol := cc+1, cr, cc
	if getBlockMode() == blockModeSolidified {
		bsr, bsc, _, _ := getNormBounds()
		if cr == bsr {
			stopRow, stopCol, startCol = bsr, bsc, bsc+1
		}
	}
	if mr, mc, ok := findNextBounded(
		cr, startCol, stopRow, stopCol, query,
	); ok {
		gSearch.mu.Lock()
		gSearch.hadPreviousMatch = true
		gSearch.mu.Unlock()
		jumpAndHighlightMatch(mr, mc, len(query))
		renderAllLines()
		return
	}

	gSearch.mu.Lock()
	hadPrev := gSearch.hadPreviousMatch
	gSearch.mu.Unlock()
	if hadPrev {
		modalAlert("Search Completed", "Search completed.", "")
	} else {
		cancelBlock()
		renderAllLines()
		modalAlert("Pattern Not Found", "Pattern not found.", "")
	}
}

func doCtrlRReplace() {
	if !doCtrlFFind() {
		return
	}

	rBuf, ok := promptSearchBox(true, "")
	if !ok {
		return
	}

	gSearch.mu.Lock()
	gSearch.replaceStr = rBuf
	qBuf := gSearch.query
	gSearch.mu.Unlock()

	qLen := len(qBuf)
	rBytes := []byte(rBuf)
	rLen := len(rBytes)
	replaceAll := false
	replacedCount := 0

	curR, curC := getCurPos()
	if getBlockMode() == blockModeSolidified {
		curR, curC, _, _ = getNormBounds()
	} else if curC >= qLen {
		curC -= qLen
	} else {
		curC = 0
	}

	origR, origC := curR, curC
	for {
		mr, mc, ok := findNextBounded(curR, curC, origR, origC, qBuf)
		if !ok {
			break
		}
		jumpAndHighlightMatch(mr, mc, qLen)
		renderAllLines()

		doRep := true
		if !replaceAll {
			activeRows, activeCols := getActiveDims()
			width := uint8(50)
			height := uint8(7)
			top := uint8(1)
			if activeRows > height {
				top = ((activeRows - height) / 2) + 1
			}
			left := uint8(1)
			if activeCols > width {
				left = ((activeCols - width) / 2) + 1
			}
			halConsoleSetCursorVis(0)
			modalDrawFrame(
				top, left, width, height,
				"Replace Confirmation",
			)
			modalDrawRowCentered(
				top+3, left, width, "Pattern matched",
			)
			modalDrawRowCentered(
				top+4,
				left,
				width,
				"Replace this occurrence?",
			)
			modalDrawRowCentered(
				top+5,
				left,
				width,
				"[Y]es  [N]o  [A]ll  [R]everse   [ESC]=Cancel",
			)
			halConsoleLocate(top+4, left+36)
			halConsoleSetCursorVis(1)

			for {
				k := halKeyboardGetKey()
				if k == 'y' || k == 'Y' || k == keyEnter {
					doRep = true
					break
				} else if k == 'n' || k == 'N' {
					doRep = false
					break
				} else if k == 'a' || k == 'A' {
					replaceAll = true
					doRep = true
					break
				} else if k == keyEsc || k == 'q' || k == 'Q' {
					cancelBlock()
					renderAllLines()
					msg := fmt.Sprintf(
						"Replace done: %d "+
							"replacement(s).",
						replacedCount,
					)
					modalAlert("Replace Done", msg, "")
					return
				}
			}
		}

		if doRep {
			unpackLine(mr)
			nextCol := mc + qLen
			gBuf.mu.Lock()
			curLen := len(gBuf.activeLineBuf)
			if curLen+rLen-qLen <= maxInputLineChars {
				newLine := make(
					[]byte, 0,
					curLen+rLen-qLen,
				)
				newLine = append(
					newLine, gBuf.activeLineBuf[:mc]...,
				)
				newLine = append(newLine, rBytes...)
				newLine = append(
					newLine,
					gBuf.activeLineBuf[mc+qLen:]...,
				)
				gBuf.activeLineBuf = newLine
				gBuf.activeLineDirty = 1
				gBuf.fileModified = 1
				gBuf.curCol = mc + rLen
				nextCol = mc + rLen
				replacedCount++
			}
			gBuf.mu.Unlock()
			packLine(mr)
			curR = mr
			curC = nextCol
		} else {
			curR = mr
			curC = mc + 1
		}

		if replacedCount > 10000 {
			break
		}
	}

	cancelBlock()
	renderAllLines()
	msg := fmt.Sprintf("Replace done: %d replacement(s).", replacedCount)
	modalAlert("Replace Done", msg, "")
}
