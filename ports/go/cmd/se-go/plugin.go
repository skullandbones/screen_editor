// plugin.go - Built-in plugins, Archetype D Plugin Palette, and Manager.
// Part of SE.COM / Linux Native Go Profile (se-go).
// Adheres strictly to UI_UX_DESIGN.md Section 8.4 and Section 12.

package main

import (
	"fmt"
)

func runRot13Line() {
	gBuf.mu.Lock()
	for i := 0; i < len(gBuf.activeLineBuf); i++ {
		ch := gBuf.activeLineBuf[i]
		if ch >= 'a' && ch <= 'z' {
			gBuf.activeLineBuf[i] = 'a' + ((ch - 'a' + 13) % 26)
		} else if ch >= 'A' && ch <= 'Z' {
			gBuf.activeLineBuf[i] = 'A' + ((ch - 'A' + 13) % 26)
		}
	}
	gBuf.activeLineDirty = 1
	gBuf.fileModified = 1
	cr := gBuf.curRow
	gBuf.mu.Unlock()
	packLine(cr)
}

func runWordCount() {
	cr, _ := getCurPos()
	packLine(cr)
	tot := getTotalLines()
	words := 0
	chars := 0

	for r := 0; r < tot; r++ {
		line := getLineBytes(r)
		chars += len(line)
		inWord := false
		for _, c := range line {
			if c == ' ' || c == '\t' {
				inWord = false
			} else if !inWord {
				inWord = true
				words++
			}
		}
	}

	msg := fmt.Sprintf("Lines: %d  Words: %d  Chars: %d", tot, words, chars)
	modalAlert("Document Statistics", msg, "")
}

func showPluginPalette() {
	activeRows, activeCols := getActiveDims()
	width := uint8(50)
	height := uint8(9)
	top := uint8(1)
	if activeRows > height {
		top = ((activeRows - height) / 2) + 1
	}
	left := uint8(1)
	if activeCols > width {
		left = ((activeCols - width) / 2) + 1
	}

	halConsoleSetCursorVis(0)
	modalDrawFrame(top, left, width, height, "Plugin Palette")
	modalDrawRowCentered(top+3, left, width, "[1] Word Count Statistics")
	modalDrawRowCentered(
		top+4, left, width,
		"[2] ROT13 Cipher (Active Line)",
	)
	modalDrawRowCentered(top+5, left, width, "[3] Z80 Assembly Beautifier")
	modalDrawRowCentered(top+6, left, width, "[ESC] Cancel")
	halConsoleFlush()

	for {
		k := halKeyboardWaitKey()
		switch k {
		case '1':
			if getIsSplashScreen() == 0 {
				renderAllLines()
			}
			runWordCount()
			return
		case '2':
			if getIsSplashScreen() == 0 {
				runRot13Line()
				renderAllLines()
			}
			return
		case '3':
			if getIsSplashScreen() == 0 {
				renderAllLines()
				beautifyAssemblyBuffer()
			}
			return
		case keyEsc, keyCtrlU:
			if getIsSplashScreen() == 0 {
				renderAllLines()
			}
			return
		}
	}
}

func pluginManagerUI() {
	prevSplash := getIsSplashScreen()
	setIsSplashScreen(1)
	halConsoleSetCursorVis(0)

	lines := []string{
		"          Installed Plugin Subsystem",
		"",
		"  Slot 0 : WORDCNT  (Document Statistics) [Active]",
		"  Slot 1 : ROT13    (ROT13 Cipher)        [Active]",
		"  Slot 2 : BEAUTIFY (Z80 Formatter)       [Active]",
		"  Slot 3 : [Empty Slot]",
		"",
		"  Status : Builtin Linux 64-Bit Subsystem",
		"  Notice : All core plugins are permanently resident.",
		"",
		"              Press any key to return",
	}

	for {
		renderCenteredTextBlock(lines, 54)
		k := halKeyboardWaitKey()
		if k == keyCtrlP {
			showPluginPalette()
			continue
		}
		break
	}

	clearScreen()
	setIsSplashScreen(prevSplash)
	if prevSplash == 0 {
		halConsoleSetCursorVis(1)
		renderAllLines()
	}
}
