// render.go - Viewport, Universal Status Bar, and Tier 1 Workspaces.
// Part of SE.COM / Linux Native Go Profile (se-go).
// Adheres strictly to UI_UX_DESIGN.md Section 4, 5, 7 and golden SE.COM.

package main

import (
	"fmt"
	"strings"
	"sync"
)

type renderState struct {
	activeRows     uint8
	activeCols     uint8
	activeTextRows uint8
	isSplashScreen uint8
	exitFlag       uint8
	resizePending  bool
	mu             sync.Mutex
}

var gRender = renderState{
	activeRows:     rows24,
	activeCols:     cols80,
	activeTextRows: textRows24,
	isSplashScreen: 1,
	exitFlag:       0,
	resizePending:  false,
}

func getActiveDims() (uint8, uint8) {
	gRender.mu.Lock()
	defer gRender.mu.Unlock()
	return gRender.activeRows, gRender.activeCols
}

func getActiveDimsWithText() (uint8, uint8, uint8) {
	gRender.mu.Lock()
	defer gRender.mu.Unlock()
	return gRender.activeRows, gRender.activeCols, gRender.activeTextRows
}

func setActiveDims(rows, cols uint8) {
	gRender.mu.Lock()
	defer gRender.mu.Unlock()
	gRender.activeRows = rows
	gRender.activeCols = cols
	if rows > 1 {
		gRender.activeTextRows = rows - 1
	} else {
		gRender.activeTextRows = 1
	}
}

func getIsSplashScreen() uint8 {
	gRender.mu.Lock()
	defer gRender.mu.Unlock()
	return gRender.isSplashScreen
}

func setIsSplashScreen(val uint8) {
	gRender.mu.Lock()
	defer gRender.mu.Unlock()
	gRender.isSplashScreen = val
}

func getExitFlag() uint8 {
	gRender.mu.Lock()
	defer gRender.mu.Unlock()
	return gRender.exitFlag
}

func setExitFlag(val uint8) {
	gRender.mu.Lock()
	defer gRender.mu.Unlock()
	gRender.exitFlag = val
}

func getResizePending() bool {
	gRender.mu.Lock()
	defer gRender.mu.Unlock()
	return gRender.resizePending
}

func setResizePending(val bool) {
	gRender.mu.Lock()
	defer gRender.mu.Unlock()
	gRender.resizePending = val
}

func clearScreen() {
	halConsoleSetAttr(attrNormal)
	halConsoleClear()
}

func locateCursor() {
	if getIsSplashScreen() != 0 {
		return
	}
	activeRows, activeCols, activeTextRows := getActiveDimsWithText()
	_ = activeRows

	gBuf.mu.Lock()
	curRow := gBuf.curRow
	viewTopRow := gBuf.viewTopRow
	viewLeftCol := gBuf.viewLeftCol
	gBuf.mu.Unlock()

	screenRow := 1 + (curRow - viewTopRow)
	if screenRow < 1 {
		screenRow = 1
	}
	if screenRow > int(activeTextRows) {
		screenRow = int(activeTextRows)
	}

	visCol := calcVisualCol()
	screenCol := 1 + (visCol - viewLeftCol)
	if screenCol < 1 {
		screenCol = 1
	}
	if screenCol > int(activeCols) {
		screenCol = int(activeCols)
	}

	halConsoleLocate(uint8(screenRow), uint8(screenCol))
}

func renderLine(docRow int) {
	_, activeCols, activeTextRows := getActiveDimsWithText()
	gBuf.mu.Lock()
	viewTopRow := gBuf.viewTopRow
	viewLeftCol := gBuf.viewLeftCol
	totLines := len(gBuf.lines)
	gBuf.mu.Unlock()

	if docRow < viewTopRow {
		return
	}
	rel := docRow - viewTopRow
	if rel >= int(activeTextRows) {
		return
	}
	screenRow := uint8(rel + 1)
	if docRow >= totLines {
		halConsoleSetAttr(attrNormal)
		halConsoleLocate(screenRow, 1)
		halConsolePutc('~')
		halConsoleClearEol()
		return
	}

	halConsoleLocate(screenRow, 1)
	text := getLineBytes(docRow)
	lineLen := len(text)
	tabW := int(gConfig.tabWidth)
	if tabW == 0 {
		tabW = 8
	}

	maxVis := int(activeCols)
	panLeft := viewLeftCol
	visCol := 0
	printed := 0
	inInv := false
	blkOff := getBlockMode() == blockModeOff
	rowInBlk := isLineInBlock(docRow) != 0

	for i := 0; i < lineLen; i++ {
		if printed >= maxVis {
			break
		}
		ch := text[i]
		wantInv := false
		if !blkOff && rowInBlk && isCharInBlock(docRow, i) != 0 {
			wantInv = true
		}

		if ch == '\t' {
			spaces := tabW - (visCol % tabW)
			for s := 0; s < spaces; s++ {
				if visCol >= panLeft && printed < maxVis {
					mf := (s+1 < spaces) ||
						(i+1 < lineLen)
					edgeInv := blkOff &&
						((panLeft > 0 &&
							printed == 0) ||
							(printed+1 == maxVis &&
								mf))
					charInv := wantInv || edgeInv
					if charInv && !inInv {
						halConsoleSetAttr(attrInverse)
						inInv = true
					} else if !charInv && inInv {
						halConsoleSetAttr(attrNormal)
						inInv = false
					}
					halConsolePutc(' ')
					printed++
				}
				visCol++
			}
		} else {
			if visCol >= panLeft && printed < maxVis {
				mf := (i + 1) < lineLen
				edgeInv := blkOff &&
					((panLeft > 0 &&
						printed == 0) ||
						(printed+1 == maxVis &&
							mf))
				charInv := wantInv || edgeInv
				if charInv && !inInv {
					halConsoleSetAttr(attrInverse)
					inInv = true
				} else if !charInv && inInv {
					halConsoleSetAttr(attrNormal)
					inInv = false
				}
				halConsolePutc(ch)
				printed++
			}
			visCol++
		}
	}

	if inInv {
		halConsoleSetAttr(attrNormal)
	}
	if printed < maxVis {
		halConsoleClearEol()
	}
}

func renderAllLines() {
	_, _, activeTextRows := getActiveDimsWithText()
	gBuf.mu.Lock()
	viewTopRow := gBuf.viewTopRow
	gBuf.mu.Unlock()

	for r := 0; r < int(activeTextRows); r++ {
		renderLine(viewTopRow + r)
	}
	renderStatusBar()
	locateCursor()
}

func renderStatusBar() {
	activeRows, activeCols := getActiveDims()

	gBuf.mu.Lock()
	curName := gBuf.currentFilename
	fileModified := gBuf.fileModified
	isLoading := gBuf.isLoadingFile
	fileFormat := gBuf.fileFormat
	viewLeftCol := gBuf.viewLeftCol
	insertMode := gBuf.insertMode
	curRow := gBuf.curRow
	totLines := len(gBuf.lines)
	gBuf.mu.Unlock()

	baseName := "(Untitled)"
	if curName != "" {
		parts := strings.Split(curName, "/")
		baseName = parts[len(parts)-1]
	}

	rawName := baseName
	if fileModified != 0 {
		if len(rawName) > 13 {
			rawName = rawName[:13]
		}
		rawName += "*"
	} else if len(rawName) > 14 {
		rawName = rawName[:14]
	}

	geomStr := " 80x24"
	if activeCols == cols120 && activeRows == rows40 {
		geomStr = "120x40"
	} else if activeCols != cols80 || activeRows != rows24 {
		geomStr = fmt.Sprintf("%3dx%-2d", activeCols, activeRows)
	}

	fmtStr := "Linux"
	if isLoading != 0 {
		fmtStr = "     "
	} else if fileFormat == fmtCPM {
		fmtStr = "CP/M "
	}

	blkMode := getBlockMode()
	field4 := ""
	if getIsSplashScreen() != 0 {
		field4 = ""
	} else if blkMode == blockModeSelecting {
		sr, sc, er, ec := getNormBounds()
		if sr == er {
			chars := ec - sc
			if chars < 0 {
				chars = 0
			}
			unit := "chars"
			if chars == 1 {
				unit = "char"
			}
			field4 = fmt.Sprintf("Sel: %d %s", chars, unit)
		} else {
			lines := (er - sr) + 1
			unit := "lines"
			if lines == 1 {
				unit = "line"
			}
			field4 = fmt.Sprintf("Sel: %d %s", lines, unit)
		}
	} else if blkMode == blockModeSolidified {
		sr, sc, er, ec := getNormBounds()
		if sr == er {
			chars := ec - sc
			if chars < 0 {
				chars = 0
			}
			if chars == 1 {
				field4 = "Block: 1 char"
			} else if chars >= 100 {
				field4 = fmt.Sprintf("Block: %dc", chars)
			} else {
				field4 = fmt.Sprintf("Block: %d chars", chars)
			}
		} else {
			lines := (er - sr) + 1
			if lines == 1 {
				field4 = "Block: 1 line"
			} else if lines >= 100 {
				field4 = fmt.Sprintf("Block: %dL", lines)
			} else {
				field4 = fmt.Sprintf("Block: %d lines", lines)
			}
		}
	} else if viewLeftCol > 0 {
		field4 = fmt.Sprintf("[Pan +%d]", viewLeftCol)
	} else if insertMode == 0 {
		field4 = "Overwrite mode"
	} else {
		field4 = "^K: Editor keys"
	}

	visCol := calcVisualCol()
	if visCol > 999 {
		visCol = 999
	}
	curLine := curRow + 1
	if curLine > 9999 {
		curLine = 9999
	}
	totDisp := totLines
	if totDisp < 1 {
		totDisp = 1
	}
	if totDisp > 9999 {
		totDisp = 9999
	}

	field5 := fmt.Sprintf(
		"Line %4d/%-4d Col %-3d",
		curLine, totDisp, visCol,
	)
	if isLoading != 0 {
		field5 = "Line    1/---- Col   0"
	}

	core := fmt.Sprintf(
		"| %-14.14s | %-6.6s | %s | %-15.15s | %-22.22s |",
		rawName, geomStr, fmtStr, field4, field5,
	)

	cols := int(activeCols)
	coreLen := len(core)
	leftPad := 0
	if cols > coreLen {
		leftPad = (cols - coreLen) / 2
	}
	rightPad := cols - (coreLen + leftPad)
	if rightPad < 0 {
		rightPad = 0
	}

	var fullBar strings.Builder
	for i := 0; i < leftPad; i++ {
		fullBar.WriteByte(' ')
	}
	fullBar.WriteString(core)
	for i := 0; i < rightPad; i++ {
		fullBar.WriteByte(' ')
	}

	barStr := fullBar.String()
	if len(barStr) > cols {
		barStr = barStr[:cols]
	}

	halConsoleLocate(activeRows, 1)
	halConsoleSetAttr(attrInverse)
	halConsolePuts(barStr)
	halConsoleSetAttr(attrNormal)
}

func renderCenteredTextBlock(lines []string, blockWidth uint8) {
	activeRows, activeCols := getActiveDims()
	availRows := int(activeRows) - 1
	if availRows < 1 {
		availRows = 23
	}

	lineCount := len(lines)
	topRow := 1
	if availRows > lineCount {
		topRow = ((availRows - lineCount) / 2) + 1
	}

	bw := int(blockWidth)
	leftCol := 2
	if int(activeCols) > bw {
		leftCol = (((int(activeCols) - bw) / 2) + 1)
		if leftCol < 2 {
			leftCol = 2
		}
	}

	clearScreen()
	for r := 1; r <= availRows; r++ {
		halConsoleLocate(uint8(r), 1)
		halConsolePutc('~')
		if r >= topRow && r < topRow+lineCount {
			line := lines[r-topRow]
			if line == "=" || line == "-" {
				ch := line[0]
				for i := 1; i < int(activeCols); i++ {
					halConsolePutc(ch)
				}
			} else if line != "" {
				halConsoleLocate(uint8(r), uint8(leftCol))
				halConsolePuts(line)
			}
		}
		halConsoleClearEol()
	}
	renderStatusBar()
}

func getSplashLines() []string {
	screenLine := "Active Screen : [80x24 (Classic Terminal)]"
	if gConfig.screenMode == mode120x40 {
		screenLine = "Active Screen : [120x40 (Modern Default)]"
	} else if gConfig.screenMode == modeNative {
		screenLine = "Active Screen : [Native (Dynamic Console)]"
	}

	ramLine := "RAM Drive     : [None Detected]"
	plugLine := "Plugin System : [Builtin]"
	linesLine := "Max Lines     : [16,384 lines]"
	if gConfig.linesMode != 0 {
		linesLine = "Max Lines     : [32,768 lines]"
	}

	return []string{
		"           SE - Screen Editor",
		"",
		"  type   [E]  or  [Enter] to edit",
		"  type   [N]              to new file",
		"  type   [O]  or  [^O]    to open file",
		"  type   [S]  or  [^S]    to save file",
		"  type   [W]  or  [^W]    to close file",
		"  type   [L]  or  [^L]    to goto line",
		"  type   [A]              for about",
		"  type   [M]              for memory info",
		"  type   [P]              for plugins",
		"  type   [^P]             for context plugin menu",
		"  type   [C]              to configure",
		"  type   [1]              set 80x24",
		"  type   [2]              set 120x40",
		"  type   [3]              set native",
		"  type   [Q]  or  [^Q]    to exit",
		"",
		screenLine,
		ramLine,
		plugLine,
		linesLine,
	}
}

func showSplashScreen() {
	setIsSplashScreen(1)
	halConsoleSetCursorVis(0)

	needRender := true
	for {
		if getResizePending() {
			setResizePending(false)
			clearScreen()
			editorApplyWinch()
			needRender = true
		}

		if needRender {
			splashLines := getSplashLines()
			renderCenteredTextBlock(splashLines, 40)
			needRender = false
		}

		k := halKeyboardGetKey()
		if k == 0 {
			continue
		}

		switch k {
		case 'e', 'E', keyEnter:
			constrainCursorViewport()
			clearScreen()
			halConsoleSetCursorVis(1)
			setIsSplashScreen(0)
			renderAllLines()
			return
		case 'n', 'N':
			bufferResetEmpty()
			clearScreen()
			halConsoleSetCursorVis(1)
			setIsSplashScreen(0)
			renderAllLines()
			return
		case 'w', 'W', keyCtrlW:
			if modalConfirmSaveChanges() != modalResCancel {
				bufferResetEmpty()
			}
			setIsSplashScreen(1)
			halConsoleSetCursorVis(0)
			needRender = true
		case 'l', 'L', keyCtrlL:
			if modalGotoLine() {
				clearScreen()
				halConsoleSetCursorVis(1)
				setIsSplashScreen(0)
				renderAllLines()
				return
			}
			setIsSplashScreen(1)
			halConsoleSetCursorVis(0)
			needRender = true
		case '1':
			clearScreen()
			gConfig.screenMode = mode80x24
			setActiveDims(rows24, cols80)
			constrainCursorViewport()
			needRender = true
		case '2':
			clearScreen()
			gConfig.screenMode = mode120x40
			setActiveDims(rows40, cols120)
			constrainCursorViewport()
			needRender = true
		case '3':
			clearScreen()
			gConfig.screenMode = modeNative
			editorApplyWinch()
			needRender = true
		case 'q', 'Q', keyCtrlQ:
			gBuf.mu.Lock()
			modified := gBuf.fileModified
			gBuf.mu.Unlock()

			if modified != 0 {
				constrainCursorViewport()
				clearScreen()
				setIsSplashScreen(0)
				halConsoleSetCursorVis(1)
				renderAllLines()
				if modalConfirmSaveChanges() != modalResCancel {
					setExitFlag(1)
					return
				}
				renderAllLines()
				return
			}
			setExitFlag(1)
			return
		case 'm', 'M':
			showMemInfoScreen()
			setIsSplashScreen(1)
			halConsoleSetCursorVis(0)
			needRender = true
		case 'c', 'C':
			showConfigScreen()
			setIsSplashScreen(1)
			halConsoleSetCursorVis(0)
			needRender = true
		case 'a', 'A':
			showAboutScreen()
			setIsSplashScreen(1)
			halConsoleSetCursorVis(0)
			needRender = true
		case 'p', 'P':
			pluginManagerUI()
			setIsSplashScreen(1)
			halConsoleSetCursorVis(0)
			needRender = true
		case keyCtrlP:
			showPluginPalette()
			setIsSplashScreen(1)
			halConsoleSetCursorVis(0)
			needRender = true
		case 'o', 'O', keyCtrlO:
			if modalConfirmSaveChanges() != modalResCancel {
				if fname := uiBrowserOpenDialog(); fname != "" {
					if fileLoad(fname) == 0 {
						tgt := getBrowserTargetLine()
						if tgt > 0 {
							setBrowserTargetLine(0)
							editorJumpToLine(tgt)
						}
						clearScreen()
						setIsSplashScreen(0)
						halConsoleSetCursorVis(1)
						renderAllLines()
						return
					}
				}
			}
			setIsSplashScreen(1)
			halConsoleSetCursorVis(0)
			needRender = true
		case 's', 'S', keyCtrlS:
			if fname := uiBrowserSaveDialog(); fname != "" {
				cr, _ := getCurPos()
				packLine(cr)
				gBuf.mu.Lock()
				fmtVal := gBuf.fileFormat
				gBuf.mu.Unlock()
				if fileSave(fname, fmtVal) == 0 {
					modalNotifyStatus(
						"Save Complete",
						"Document saved to disk.",
					)
				}
			}
			setIsSplashScreen(1)
			halConsoleSetCursorVis(0)
			needRender = true
		}
	}
}

func showAboutScreen() {
	prevSplash := getIsSplashScreen()
	setIsSplashScreen(1)
	halConsoleSetCursorVis(0)

	aboutLines := []string{
		"               SE - Screen Editor",
		"         version 1.2.1 (2026-11-04) (Go)",
		"                 by Dean Jenkins",
		"",
		"  Google Antigravity 2.26.0 & Gemini 3.8 FLASH",
		"",
		"   Open source software under the MIT License",
		"",
		"            Press any key to continue",
	}

	for {
		renderCenteredTextBlock(aboutLines, 48)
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

func showHelpScreen() {
	prevSplash := getIsSplashScreen()
	setIsSplashScreen(1)
	halConsoleSetCursorVis(0)

	helpLines := []string{
		"=",
		"                               EDITOR MODE KEYS",
		"=",
		"  FILE & SYSTEM:",
		"    Ctrl+O           Open file screen        " +
			"Ctrl+S          Save file screen",
		"    Ctrl+W           Close file to splash    " +
			"Ctrl+Q          Quit to OS",
		"    Ctrl+K           Help / Solidify block   " +
			"Ctrl+P          Plugins pop-up",
		"    Ctrl+Z           Plugin Manager          " +
			"Ctrl+Y          Beautify text",
		"  NAVIGATION & SEARCH:",
		"    Arrow Keys       Move Up/Down/Left/Right " +
			"Ctrl+A / Home   Start of line",
		"    Ctrl+U / PgUp    Page Up                 " +
			"Ctrl+E / End    End of line",
		"    Ctrl+V / PgDn    Page Down               " +
			"Ctrl+T / ^Home  Top of file",
		"    Ctrl+L           Goto line number        " +
			"Ctrl+G / ^End   Bottom of file",
		"    Ctrl+F           Find text               " +
			"Ctrl+N          Find next",
		"    Ctrl+R           Search and Replace      " +
			"Ctrl+I / Tab    Toggle find case",
		"  EDITING & BLOCK:",
		"    Insert           Toggle Insert/Overwrite " +
			"Enter           New line / Lock",
		"    ASCII 32..126    Insert/Overwrite text   " +
			"Backspace       Delete left / join",
		"    Delete / Ctrl+D  Delete char or block    " +
			"Ctrl+B          Start/Toggle block",
		"    Ctrl+C / Ctrl+X  Copy / Move block       " +
			"ESC             Clear block",
		"-",
		"                          Press any key to continue",
	}

	for {
		renderCenteredTextBlock(helpLines, 78)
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

func getConfigLines(sel int) []string {
	screenDesc := "[80x24 (Classic Terminal)]"
	if gConfig.screenMode == mode120x40 {
		screenDesc = "[120x40 (Modern Default)]"
	} else if gConfig.screenMode == modeNative {
		screenDesc = "[Native (Dynamic Console)]"
	}

	tabDesc := fmt.Sprintf("[%d spaces]", gConfig.tabWidth)

	linesDesc := "[16,384 lines]"
	if gConfig.linesMode != 0 {
		linesDesc = "[32,768 lines]"
	}

	ramDesc := "[Protected]"
	switch gConfig.ramdriveMode {
	case ramdrvModeOverwrite:
		ramDesc = "[Overwrite]"
	case ramdrvModeHibernate:
		ramDesc = "[Hibernate]"
	case ramdrvModeDisabled:
		ramDesc = "[Disabled]"
	}

	plugDesc := "[Autoload]"
	if gConfig.pluginMode == pluginModeOndemand {
		plugDesc = "[On-demand]"
	} else if gConfig.pluginMode == pluginModeDisabled {
		plugDesc = "[Disabled]"
	}

	indentDesc := "[On]"
	if gConfig.autoIndent == 0 {
		indentDesc = "[Off]"
	}

	items := []struct {
		label string
		val   string
	}{
		{"Screen Geometry", screenDesc},
		{"Tab Width", tabDesc},
		{"Max Document Lines", linesDesc},
		{"RAM Drive Mode", ramDesc},
		{"Plugin Manager", plugDesc},
		{"Auto-Indent", indentDesc},
	}

	var lines []string
	lines = append(lines, "          Configuration Manager")
	lines = append(lines, "")
	for i, it := range items {
		marker := "  "
		if i == sel {
			marker = "> "
		}
		lines = append(
			lines,
			fmt.Sprintf("%s%-20s : %s", marker, it.label, it.val),
		)
	}
	lines = append(lines, "")
	lines = append(lines, "  [Up/Down] Select  [Enter/Space] Toggle")
	lines = append(lines, "  [S] Save Configuration  [ESC] Return")
	return lines
}

func toggleConfigItem(sel int) {
	switch sel {
	case 0:
		gConfig.screenMode = (gConfig.screenMode + 1) % 3
		if gConfig.screenMode == mode80x24 {
			setActiveDims(rows24, cols80)
		} else if gConfig.screenMode == mode120x40 {
			setActiveDims(rows40, cols120)
		} else {
			editorApplyWinch()
		}
	case 1:
		if gConfig.tabWidth == 8 {
			gConfig.tabWidth = 4
		} else {
			gConfig.tabWidth = 8
		}
	case 2:
		gConfig.linesMode = (gConfig.linesMode + 1) % 2
	case 3:
		gConfig.ramdriveMode = (gConfig.ramdriveMode + 1) % 4
	case 4:
		gConfig.pluginMode = (gConfig.pluginMode + 1) % 3
	case 5:
		if gConfig.autoIndent != 0 {
			gConfig.autoIndent = 0
		} else {
			gConfig.autoIndent = 1
		}
	}
}

func showConfigScreen() {
	prevSplash := getIsSplashScreen()
	setIsSplashScreen(1)
	halConsoleSetCursorVis(0)

	sel := 0
	for {
		lines := getConfigLines(sel)
		renderCenteredTextBlock(lines, 48)

		k := halKeyboardWaitKey()
		switch k {
		case keyUp:
			if sel > 0 {
				sel--
			} else {
				sel = 5
			}
		case keyDown:
			if sel < 5 {
				sel++
			} else {
				sel = 0
			}
		case keyEnter, ' ':
			toggleConfigItem(sel)
		case 's', 'S':
			if configSave() == 0 {
				modalNotifyStatus(
					"Configuration Saved",
					"Settings written to SE.CFG",
				)
			}
		case keyEsc, keyCtrlU:
			clearScreen()
			setIsSplashScreen(prevSplash)
			if prevSplash == 0 {
				halConsoleSetCursorVis(1)
				renderAllLines()
			}
			return
		}
	}
}

func showMemInfoScreen() {
	prevSplash := getIsSplashScreen()
	setIsSplashScreen(1)
	halConsoleSetCursorVis(0)

	gBuf.mu.Lock()
	totLines := len(gBuf.lines)
	docBytes := 0
	for _, l := range gBuf.lines {
		docBytes += len(l)
	}
	gBuf.mu.Unlock()

	lines := []string{
		"             System & Memory Diagnostics",
		"",
		"  Host Platform       : Linux 64-bit (Go)",
		"  Target Architecture : x86_64 / Native",
		fmt.Sprintf("  Document Lines      : %d lines", totLines),
		fmt.Sprintf("  Document Text Size  : %d bytes", docBytes),
		"  Line Slot Capacity  : Dynamic (Virtual Heap)",
		"  Active Line Buffer  : 1,000 bytes max",
		"  Plugin Architecture : 64-Bit Builtin System",
		"",
		"              Press any key to return",
	}

	for {
		renderCenteredTextBlock(lines, 48)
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
