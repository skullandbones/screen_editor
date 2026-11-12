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

var paletteItems = [][2]string{
	{"WORDCNT", "Modal Dialog Summary"},
	{"ROT13", "Mutates Active Document"},
	{"BEAUTIFY", "Mutates Active Document"},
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

	title := "        Plugins for Editor (Run Plugin)         "
	if getIsSplashScreen() != 0 {
		title = "          All Available Installed Plugins       "
	}

	sel := 0
	halConsoleSetCursorVis(0)

	for {
		modalDrawFrame(top, left, width, height, title)

		for i := 0; i < 3; i++ {
			marker := ' '
			if i == sel {
				marker = '>'
			}
			name := paletteItems[i][0]
			desc := paletteItems[i][1]
			lineStr := fmt.Sprintf(
				"%c[%d] %-13s%-30s",
				marker, i, name, desc,
			)
			modalDrawRowLeft(top+3+uint8(i), left, width, lineStr)
		}

		modalDrawHorizBorder(top+6, left, width)
		modalDrawRowCentered(
			top+7, left, width,
			" [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ",
		)
		halConsoleFlush()

		k := halKeyboardWaitKey()
		if k == 0 {
			continue
		}
		if k == keyEsc || k == keyCtrlP || k == 'q' || k == 'Q' {
			if getIsSplashScreen() == 0 {
				halConsoleSetCursorVis(1)
				renderAllLines()
			}
			return
		}
		if k == keyUp {
			if sel > 0 {
				sel--
			} else {
				sel = 2
			}
			continue
		}
		if k == keyDown || k == keyTab {
			sel = (sel + 1) % 3
			continue
		}
		if k >= '0' && k <= '2' {
			sel = int(k - '0')
			break
		}
		if k == keyEnter {
			break
		}
	}

	if getIsSplashScreen() == 0 {
		halConsoleSetCursorVis(1)
	}
	if sel == 0 {
		if getIsSplashScreen() == 0 {
			renderAllLines()
		}
		runWordCount()
	} else if sel == 1 {
		runRot13Line()
		if getIsSplashScreen() == 0 {
			renderAllLines()
		}
	} else if sel == 2 {
		beautifyAssemblyBuffer()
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
