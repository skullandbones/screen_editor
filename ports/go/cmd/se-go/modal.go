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
	modalDrawFrame(top, left, width, height, "File Not Found")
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

	res := modalConfirm(
		"Unsaved Modifications",
		"Any unsaved edits will be lost if discarded.",
		"Save changes?",
	)
	if res == modalResYes {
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
	} else if res == modalResNo {
		gBuf.mu.Lock()
		gBuf.fileModified = 0
		gBuf.mu.Unlock()
	}
	return res
}

func modalConfirm(title, desc, question string) uint8 {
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

	if desc != "" {
		modalDrawRowCentered(top+3, left, width, desc)
	}
	if question != "" {
		modalDrawRowCentered(top+4, left, width, question)
	}
	modalDrawRowCentered(
		top+5, left, width,
		"[Y]es      [N]o      [ESC]=Cancel",
	)
	halConsoleFlush()

	sel := 0
	for {
		k := halKeyboardWaitKey()
		switch k {
		case 'y', 'Y':
			halConsoleSetCursorVis(1)
			return modalResYes
		case 'n', 'N':
			halConsoleSetCursorVis(1)
			return modalResNo
		case keyEsc, keyCtrlU:
			halConsoleSetCursorVis(1)
			return modalResCancel
		case keyLeft:
			if sel > 0 {
				sel--
			} else {
				sel = 2
			}
		case keyRight, keyTab:
			sel = (sel + 1) % 3
		case keyEnter:
			halConsoleSetCursorVis(1)
			switch sel {
			case 0:
				return modalResYes
			case 1:
				return modalResNo
			default:
				return modalResCancel
			}
		}
	}
}

func modalConfirm50x7(title, msg1, msg2 string) uint8 {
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

	if msg1 != "" {
		modalDrawRowLeft(top+3, left, width, msg1)
	}
	if msg2 != "" {
		modalDrawRowCentered(top+4, left, width, msg2)
	}
	modalDrawRowCentered(
		top+5, left, width,
		" [Y]es      [N]o      [ESC]=Cancel",
	)
	halConsoleFlush()

	sel := 0
	for {
		k := halKeyboardWaitKey()
		if k == 0 {
			continue
		}
		switch k {
		case 'y', 'Y':
			halConsoleSetCursorVis(1)
			return modalResYes
		case 'n', 'N':
			halConsoleSetCursorVis(1)
			return modalResNo
		case keyEsc, keyCtrlU:
			halConsoleSetCursorVis(1)
			return modalResCancel
		case keyLeft:
			if sel > 0 {
				sel--
			} else {
				sel = 2
			}
		case keyRight, keyTab:
			sel = (sel + 1) % 3
		case keyEnter:
			halConsoleSetCursorVis(1)
			switch sel {
			case 0:
				return modalResYes
			case 1:
				return modalResNo
			default:
				return modalResCancel
			}
		}
	}
}

func modalPromptInput50x7(
	title, desc, boxPrompt, keys string,
	bufStr *string, maxLen int,
) uint8 {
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

	buf := []byte(*bufStr)
	if len(buf) > 24 {
		buf = buf[:24]
	}
	cursorPos := len(buf)

	halConsoleSetCursorVis(0)
	modalDrawFrame(top, left, width, height, title)
	modalDrawRowLeft(top+3, left, width, desc)
	cleanKeys := strings.Trim(keys, "| ")
	modalDrawRowCentered(top+5, left, width, cleanKeys)

	for {
		halConsoleLocate(top+4, left)
		halConsolePuts(boxPrompt)
		for i := 0; i < 24; i++ {
			if i < len(buf) {
				halConsolePutc(buf[i])
			} else {
				halConsolePutc(' ')
			}
		}
		suffixPad := int(width) - (len(boxPrompt) + 24 + 2)
		if suffixPad < 0 {
			suffixPad = 0
		}
		halConsolePutc(']')
		for i := 0; i < suffixPad; i++ {
			halConsolePutc(' ')
		}
		halConsolePutc('|')

		halConsoleLocate(
			top+4,
			left+uint8(len(boxPrompt))+uint8(cursorPos),
		)
		halConsoleSetCursorVis(1)
		halConsoleFlush()

		k := halKeyboardWaitKey()
		if k == 0 {
			continue
		}
		if k == keyEnter {
			halConsoleSetCursorVis(0)
			if len(buf) == 0 {
				continue
			}
			*bufStr = string(buf)
			return modalResYes
		}
		if k == keyEsc || k == keyCtrlU {
			halConsoleSetCursorVis(0)
			return modalResCancel
		}
		if k == keyLeft {
			if cursorPos > 0 {
				cursorPos--
			}
		} else if k == keyRight {
			if cursorPos < len(buf) {
				cursorPos++
			}
		} else if k == keyHome || k == keyCtrlA {
			cursorPos = 0
		} else if k == keyEnd || k == keyCtrlE {
			cursorPos = len(buf)
		} else if k == keyBs || k == keyBsAlt {
			if cursorPos > 0 {
				buf = append(
					buf[:cursorPos-1],
					buf[cursorPos:]...,
				)
				cursorPos--
			}
		} else if k == keyDel || k == keyCtrlD {
			if cursorPos < len(buf) {
				buf = append(
					buf[:cursorPos],
					buf[cursorPos+1:]...,
				)
			}
		} else if k >= 32 && k <= 126 &&
			len(buf)+1 < maxLen && len(buf) < 24 {
			tail := append([]byte{k}, buf[cursorPos:]...)
			buf = append(buf[:cursorPos], tail...)
			cursorPos++
		}
	}
}

func modalConfirmOverwrite(filename string) uint8 {
	return modalConfirm50x7(
		"Overwrite File",
		" File already exists. Overwrite?",
		"Existing contents will be replaced.",
	)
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
	modalDrawRowCentered(
		top+3,
		left,
		width,
		"Enter line number to jump to",
	)
	modalDrawRowCentered(top+4, left, width, "Goto line: [     ]")
	modalDrawRowCentered(
		top+5,
		left,
		width,
		"[Enter]=Goto Line     [ESC]=Cancel",
	)

	// Position cursor at first digit inside brackets: left + 28
	fieldCol := left + 28
	halConsoleLocate(top+4, fieldCol)
	halConsoleSetCursorVis(1)
	halConsoleFlush()

	var buf []byte
	maxDigits := 5

	for {
		k := halKeyboardWaitKey()
		if k == keyEnter {
			halConsoleSetCursorVis(0)
			if len(buf) == 0 {
				if getIsSplashScreen() == 0 {
					halConsoleSetCursorVis(1)
					renderAllLines()
				}
				return false
			}
			break
		}
		if k == keyEsc || k == keyCtrlU {
			halConsoleSetCursorVis(0)
			if getIsSplashScreen() == 0 {
				halConsoleSetCursorVis(1)
				renderAllLines()
			}
			return false
		}
		if k == keyBs || k == 8 || k == 127 {
			if len(buf) > 0 {
				buf = buf[:len(buf)-1]
				halConsolePuts("\x08 \x08")
				halConsoleFlush()
			}
		} else if k >= '0' && k <= '9' {
			if len(buf) < maxDigits {
				buf = append(buf, byte(k))
				halConsolePutc(byte(k))
				halConsoleFlush()
			}
		}
	}

	val := string(buf)
	jumped := false
	if n, err := strconv.Atoi(strings.TrimSpace(val)); err == nil && n > 0 {
		editorJumpToLine(n)
		jumped = true
	}
	if getIsSplashScreen() == 0 {
		halConsoleSetCursorVis(1)
		renderAllLines()
	}
	return jumped
}
