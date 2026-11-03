// modal.go - Tier 2 Centered Framed Modal Dialogs (Archetypes A, B, C).
// Part of SE.COM / Linux Native Go Profile (se-go).
// Adheres strictly to UI_UX_DESIGN.md Section 8 and golden SE.COM.

package main

import (
	"fmt"
	"strconv"
	"strings"
)

const (
	modalResYes    = 1
	modalResNo     = 2
	modalResCancel = 3
)

const modalBoxWidth = 50

func modalDrawHorizBorder(row, left, width uint8) {
	innerW := int(width) - 2
	if innerW < 0 {
		innerW = 0
	}
	halConsoleLocate(row, left)
	halConsolePuts(fmt.Sprintf("+%s+", strings.Repeat("-", innerW)))
}

func modalDrawRowCentered(row, left, width uint8, s string) {
	innerW := int(width) - 2
	if innerW < 0 {
		innerW = 0
	}
	trunc := s
	if len(trunc) > innerW {
		trunc = trunc[:innerW]
	}
	pad := (innerW - len(trunc)) / 2
	rpad := innerW - pad - len(trunc)
	halConsoleLocate(row, left)
	halConsolePuts(fmt.Sprintf(
		"|%s%s%s|",
		strings.Repeat(" ", pad),
		trunc,
		strings.Repeat(" ", rpad),
	))
}

func modalDrawRowLeft(row, left, width uint8, s string) {
	innerW := int(width) - 2
	if innerW < 0 {
		innerW = 0
	}
	trunc := s
	if len(trunc) > innerW {
		trunc = trunc[:innerW]
	}
	rpad := innerW - len(trunc)
	halConsoleLocate(row, left)
	halConsolePuts(fmt.Sprintf("|%s%s|", trunc, strings.Repeat(" ", rpad)))
}

func modalDrawFrame(top, left, width, height uint8, title string) {
	modalDrawHorizBorder(top, left, width)
	modalDrawRowCentered(top+1, left, width, title)
	modalDrawHorizBorder(top+2, left, width)
	for r := uint8(3); r < height-1; r++ {
		modalDrawRowCentered(top+r, left, width, "")
	}
	modalDrawHorizBorder(top+height-1, left, width)
}

func modalAlert(title, line1, line2 string) {
	activeRows, activeCols := getActiveDims()
	width := uint8(modalBoxWidth)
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
	if line1 != "" {
		modalDrawRowCentered(top+3, left, width, line1)
	}
	if line2 != "" {
		modalDrawRowCentered(top+4, left, width, line2)
	}
	modalDrawRowCentered(top+5, left, width, "Press any key to continue")
	halConsoleFlush()

	halKeyboardWaitKey()
	if getIsSplashScreen() == 0 {
		halConsoleSetCursorVis(1)
		renderAllLines()
	}
}

func modalNotifyStatus(title, msg string) {
	modalAlert(title, msg, "")
}

func modalFileNotFound(filename string) {
	activeRows, activeCols := getActiveDims()
	width := uint8(modalBoxWidth)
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
	modalDrawFrame(top, left, width, height, "File Error")
	modalDrawRowCentered(
		top+3,
		left,
		width,
		fmt.Sprintf("File '%s' not found.", filename),
	)
	modalDrawRowCentered(top+5, left, width, "Press any key to continue")
	halConsoleFlush()

	halKeyboardWaitKey()
	if getIsSplashScreen() == 0 {
		halConsoleSetCursorVis(1)
		renderAllLines()
	}
}

func modalConfirmSaveChanges() uint8 {
	gBuf.mu.Lock()
	modified := gBuf.fileModified
	gBuf.mu.Unlock()

	if modified == 0 {
		return modalResNo
	}

	activeRows, activeCols := getActiveDims()
	width := uint8(modalBoxWidth)
	height := uint8(8)
	top := uint8(1)
	if activeRows > height {
		top = ((activeRows - height) / 2) + 1
	}
	left := uint8(1)
	if activeCols > width {
		left = ((activeCols - width) / 2) + 1
	}

	halConsoleSetCursorVis(0)
	modalDrawFrame(top, left, width, height, "Unsaved Modifications")
	modalDrawRowCentered(
		top+3,
		left,
		width,
		"Any unsaved edits will be lost if discarded.",
	)
	modalDrawRowCentered(top+4, left, width, "Save changes?")
	modalDrawRowCentered(
		top+6, left, width,
		"[Y]es      [N]o      [ESC]=Cancel",
	)
	halConsoleFlush()

	for {
		k := halKeyboardWaitKey()
		switch k {
		case 'y', 'Y':
			cr, _ := getCurPos()
			packLine(cr)
			gBuf.mu.Lock()
			curName := gBuf.currentFilename
			fmtVal := gBuf.fileFormat
			gBuf.mu.Unlock()

			if curName == "" {
				if fname := uiBrowserSaveDialog(); fname != "" {
					if fileSave(fname, fmtVal) == 0 {
						return modalResYes
					}
				}
				return modalResCancel
			}
			if fileSave(curName, fmtVal) == 0 {
				return modalResYes
			}
			return modalResCancel
		case 'n', 'N':
			return modalResNo
		case keyEsc, keyCtrlU:
			return modalResCancel
		}
	}
}

func modalConfirmOverwrite(filename string) uint8 {
	activeRows, activeCols := getActiveDims()
	width := uint8(modalBoxWidth)
	height := uint8(8)
	top := uint8(1)
	if activeRows > height {
		top = ((activeRows - height) / 2) + 1
	}
	left := uint8(1)
	if activeCols > width {
		left = ((activeCols - width) / 2) + 1
	}

	halConsoleSetCursorVis(0)
	modalDrawFrame(top, left, width, height, "File Exists")
	modalDrawRowCentered(
		top+3,
		left,
		width,
		fmt.Sprintf("File '%s' already exists.", filename),
	)
	modalDrawRowCentered(top+4, left, width, "Overwrite existing file?")
	modalDrawRowCentered(
		top+6, left, width,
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

func modalPromptTextInBox(
	row, left, maxLen uint8,
	prompt, defVal string,
) string {
	buf := []byte(defVal)
	pos := len(buf)

	for {
		halConsoleLocate(row, left)
		halConsolePuts(prompt)
		disp := string(buf)
		maxInput := int(maxLen) - len(prompt)
		if maxInput < 0 {
			maxInput = 0
		}
		if len(disp) > maxInput {
			disp = disp[:maxInput]
		}
		halConsolePuts(disp)
		if len(disp) < maxInput {
			halConsolePuts(strings.Repeat(" ", maxInput-len(disp)))
		}
		halConsoleLocate(row, left+uint8(len(prompt))+uint8(pos))
		halConsoleSetCursorVis(1)
		halConsoleFlush()

		k := halKeyboardWaitKey()
		switch k {
		case keyEnter:
			halConsoleSetCursorVis(0)
			return string(buf)
		case keyEsc, keyCtrlU:
			halConsoleSetCursorVis(0)
			return ""
		case keyBs:
			if pos > 0 {
				buf = append(buf[:pos-1], buf[pos:]...)
				pos--
			}
		case keyDel:
			if pos < len(buf) {
				buf = append(buf[:pos], buf[pos+1:]...)
			}
		case keyLeft:
			if pos > 0 {
				pos--
			}
		case keyRight:
			if pos < len(buf) {
				pos++
			}
		case keyHome, keyCtrlA:
			pos = 0
		case keyEnd, keyCtrlE:
			pos = len(buf)
		default:
			if k >= 32 && k <= 126 && len(buf) < maxInput {
				tailPart := append([]byte{k}, buf[pos:]...)
				buf = append(buf[:pos], tailPart...)
				pos++
			}
		}
	}
}

func modalGotoLine() bool {
	activeRows, activeCols := getActiveDims()
	width := uint8(modalBoxWidth)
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
	modalDrawFrame(top, left, width, height, "Goto Line")
	val := modalPromptTextInBox(top+3, left+4, width-8, "Line Number: ", "")
	if val == "" {
		return false
	}

	if n, err := strconv.Atoi(strings.TrimSpace(val)); err == nil && n > 0 {
		editorJumpToLine(n)
		return true
	}
	modalAlert("Input Error", "Invalid line number.", "")
	return false
}
