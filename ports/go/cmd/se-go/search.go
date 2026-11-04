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

	limit := startRow
	if limit >= tot {
		limit = tot - 1
	}
	for r := 0; r <= limit; r++ {
		line := getLineBytes(r)
		if col, ok := findSubslice(line, qBytes, 0, caseSens); ok {
			if r < startRow || col < startCol {
				return r, col, true
			}
		}
	}
	return 0, 0, false
}

func findNext() bool {
	gSearch.mu.Lock()
	q := gSearch.query
	gSearch.mu.Unlock()

	if q == "" {
		return false
	}

	cr, cc := getCurPos()
	packLine(cr)

	startCol := cc + 1
	if r, c, ok := findNextFrom(cr, startCol, q); ok {
		gSearch.mu.Lock()
		gSearch.hadPreviousMatch = true
		gSearch.mu.Unlock()

		gBuf.mu.Lock()
		gBuf.curRow = r
		gBuf.curCol = c
		gBuf.mu.Unlock()

		unpackLine(r)
		vis := calcVisualCol()
		gBuf.mu.Lock()
		gBuf.targetVisCol = vis
		gBuf.mu.Unlock()

		constrainCursorViewport()
		renderAllLines()
		return true
	}
	return false
}

func findRepeatNext() {
	gSearch.mu.Lock()
	q := gSearch.query
	gSearch.mu.Unlock()

	if q == "" {
		modalAlert("Search Notice", "No previous search pattern.", "")
		return
	}
	if !findNext() {
		modalAlert("Search Notice", "Pattern not found.", "")
	}
}

func replaceSingleMatch(r, c int, query, replaceStr string) {
	line := getLineBytes(r)
	qLen := len(query)
	if c+qLen > len(line) {
		return
	}

	var newLine []byte
	newLine = append(newLine, line[:c]...)
	newLine = append(newLine, replaceStr...)
	newLine = append(newLine, line[c+qLen:]...)

	gBuf.mu.Lock()
	gBuf.lines[r] = newLine
	gBuf.curCol = c + len(replaceStr)
	gBuf.fileModified = 1
	gBuf.mu.Unlock()

	unpackLine(r)
	vis := calcVisualCol()
	gBuf.mu.Lock()
	gBuf.targetVisCol = vis
	gBuf.mu.Unlock()

	updateHorizontalPan()
	renderAllLines()
}

func replaceAllMatches(query, replaceStr string, caseSens bool) int {
	tot := getTotalLines()
	qBytes := []byte(query)
	rBytes := []byte(replaceStr)
	count := 0

	for r := 0; r < tot; r++ {
		line := getLineBytes(r)
		var newLine []byte
		idx := 0
		modifiedLine := false

		for idx < len(line) {
			col, ok := findSubslice(line, qBytes, idx, caseSens)
			if ok {
				newLine = append(newLine, line[idx:col]...)
				newLine = append(newLine, rBytes...)
				idx = col + len(qBytes)
				count++
				modifiedLine = true
			} else {
				newLine = append(newLine, line[idx:]...)
				break
			}
		}

		if modifiedLine {
			if len(newLine) > maxLineChars {
				newLine = newLine[:maxLineChars]
			}
			gBuf.mu.Lock()
			gBuf.lines[r] = newLine
			gBuf.fileModified = 1
			gBuf.mu.Unlock()
		}
	}
	return count
}

func executeSearchReplace(
	query, replaceStr string,
	replaceAllFlag bool,
	caseSens bool,
) {
	gSearch.mu.Lock()
	gSearch.query = query
	gSearch.replaceStr = replaceStr
	gSearch.caseSensitive = caseSens
	gSearch.hadPreviousMatch = false
	gSearch.mu.Unlock()

	if query == "" {
		return
	}

	cr, cc := getCurPos()
	packLine(cr)

	if !replaceAllFlag {
		r, c, ok := findNextFrom(cr, cc, query)
		if !ok {
			modalAlert("Search Notice", "Pattern not found.", "")
			return
		}

		gBuf.mu.Lock()
		gBuf.curRow = r
		gBuf.curCol = c
		gBuf.mu.Unlock()

		unpackLine(r)
		vis := calcVisualCol()
		gBuf.mu.Lock()
		gBuf.targetVisCol = vis
		gBuf.mu.Unlock()

		constrainCursorViewport()
		renderAllLines()

		if replaceStr != "" {
			res := modalConfirmYesNo(
				"Replace Confirmation",
				"Replace occurrence at cursor?",
			)
			if res == modalResYes {
				replaceSingleMatch(r, c, query, replaceStr)
			}
		}
	} else {
		count := replaceAllMatches(query, replaceStr, caseSens)
		unpackLine(cr)
		renderAllLines()
		modalNotifyStatus(
			"Replace Complete",
			fmt.Sprintf("Replaced %d occurrences.", count),
		)
	}
}

func modalSearchReplaceDialog(isReplace bool) {
	activeRows, activeCols := getActiveDims()
	width := uint8(50)
	height := uint8(10)
	if isReplace {
		height = 12
	}

	top := uint8(1)
	if activeRows > height {
		top = ((activeRows - height) / 2) + 1
	}
	left := uint8(1)
	if activeCols > width {
		left = ((activeCols - width) / 2) + 1
	}

	gSearch.mu.Lock()
	defQuery := gSearch.query
	defReplace := gSearch.replaceStr
	caseSens := gSearch.caseSensitive
	gSearch.mu.Unlock()

	halConsoleSetCursorVis(0)
	title := "Search Document"
	if isReplace {
		title = "Search & Replace"
	}
	modalDrawFrame(top, left, width, height, title)

	query := modalPromptTextInBox(
		top+3, left+2, width-4,
		"Find: ", defQuery,
	)
	if query == "" && defQuery == "" {
		renderAllLines()
		return
	}
	if query == "" {
		query = defQuery
	}

	replaceStr := ""
	replaceAll := false
	if isReplace {
		replaceStr = modalPromptTextInBox(
			top+5,
			left+2,
			width-4,
			"Replace: ",
			defReplace,
		)
		rOpt := modalConfirmYesNo(
			"Replace Scope",
			"Replace all occurrences in document?",
		)
		if rOpt == modalResCancel {
			renderAllLines()
			return
		}
		replaceAll = (rOpt == modalResYes)
	}

	executeSearchReplace(query, replaceStr, replaceAll, caseSens)
}

func modalConfirmYesNo(title, prompt string) uint8 {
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
	modalDrawFrame(top, left, width, height, title)
	modalDrawRowCentered(top+3, left, width, prompt)
	modalDrawRowCentered(
		top+5, left, width,
		"[Y]es      [N]o      [ESC]=Cancel",
	)
	halConsoleFlush()

	for {
		k := halKeyboardWaitKey()
		switch k {
		case 'y', 'Y':
			return modalResYes
		case 'n', 'N':
			return modalResNo
		case keyEsc, keyCtrlU:
			return modalResCancel
		}
	}
}
