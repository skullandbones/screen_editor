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
			lines := er - sr
			if ec > 0 {
				lines++
			} else if lines == 0 {
				lines = 1
			}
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
			lines := er - sr
			if ec > 0 {
				lines++
			} else if lines == 0 {
				lines = 1
			}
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
		case 'p', 'P', keyCtrlZ:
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
		"    Ctrl+Y           Beautify text",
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

func showConfigScreen() {
	prevSplash := getIsSplashScreen()
	setIsSplashScreen(1)
	halConsoleSetCursorVis(0)

	cfgSaved := false
	for {
		activeRows, activeCols := getActiveDims()
		_ = activeRows
		colsU := int(activeCols)
		titlePad := 1
		if colsU > 33 {
			titlePad = (colsU - 1 - 32) / 2
		}
		optPad := 1
		if colsU > 60 {
			optPad = (colsU - 59) / 2
		}
		footPad := 1
		if colsU > 50 {
			footPad = ((colsU - 1 - 49) / 2) - 1
		}

		statusVal := "[Default (No SE.CFG found)]"
		if cfgSaved {
			statusVal = "[Saved to local drive (SE.CFG)]"
		} else if gConfig.configLoaded != 0 {
			statusVal = "[Loaded from local drive (SE.CFG)]"
		}

		geomVal := "[80x24 (Classic Terminal)]"
		switch gConfig.screenMode {
		case mode120x40:
			geomVal = "[120x40 (Modern Default)]"
		case modeNative:
			geomVal = "[Native (Dynamic Console)]"
		}

		ramVal := "[Protected]"
		switch gConfig.ramdriveMode {
		case ramdrvModeOverwrite:
			ramVal = "[Overwrite]"
		case ramdrvModeHibernate:
			ramVal = "[Hibernate]"
		case ramdrvModeDisabled:
			ramVal = "[Disabled]"
		}

		linesVal := "[16K (16,384 Lines)]"
		if gConfig.linesMode != 0 {
			linesVal = "[32K (32,768 Lines)]"
		}

		tabVal := "[8 Spaces (Default)]"
		if gConfig.tabWidth == 4 {
			tabVal = "[4 Spaces]"
		}

		plugVal := "[Builtin]"

		titleStr := strings.Repeat(" ", titlePad) +
			"SE - Screen Editor Configuration"
		statusLine := strings.Repeat(" ", optPad) +
			"Config Status      : " + statusVal
		geomLine := strings.Repeat(" ", optPad) +
			"1. Screen Geometry : " + geomVal
		ramLine := strings.Repeat(" ", optPad) +
			"2. RAM Drive Mode   : " + ramVal
		linesLine := strings.Repeat(" ", optPad) +
			"3. Max Doc Lines   : " + linesVal
		tabLine := strings.Repeat(" ", optPad) +
			"4. Tab Width       : " + tabVal
		plugLine := strings.Repeat(" ", optPad) +
			"5. Plugin Manager  : " + plugVal
		footLine := strings.Repeat(" ", footPad) +
			"[1-5]=Toggle Option   [S]=Save Config   [ESC]=Exit"

		cfgLines := []string{
			titleStr,
			"",
			statusLine,
			"",
			geomLine,
			ramLine,
			linesLine,
			tabLine,
			plugLine,
			"",
			footLine,
		}

		bw := activeCols - 2
		if bw < 78 {
			bw = 78
		}
		renderCenteredTextBlock(cfgLines, bw)

		k := halKeyboardWaitKey()
		if k == keyEsc || k == keyEnter || k == 'q' || k == 'Q' {
			break
		}
		if k == keyCtrlP {
			showPluginPalette()
			continue
		}
		switch k {
		case '1':
			clearScreen()
			if gConfig.screenMode == mode80x24 {
				gConfig.screenMode = mode120x40
				setActiveDims(rows40, cols120)
			} else {
				gConfig.screenMode = mode80x24
				setActiveDims(rows24, cols80)
			}
			constrainCursorViewport()
		case '2':
			switch gConfig.ramdriveMode {
			case ramdrvModeProtected:
				gConfig.ramdriveMode = ramdrvModeHibernate
			case ramdrvModeHibernate:
				gConfig.ramdriveMode = ramdrvModeOverwrite
			default:
				gConfig.ramdriveMode = ramdrvModeProtected
			}
		case '3':
			if gConfig.linesMode != 0 {
				gConfig.linesMode = 0
			} else {
				gConfig.linesMode = 1
			}
		case '4':
			if gConfig.tabWidth == 4 {
				gConfig.tabWidth = 8
			} else {
				gConfig.tabWidth = 4
			}
		case '5':
			gConfig.pluginMode = (gConfig.pluginMode + 1) % 3
		case 's', 'S':
			if configSave() == 0 {
				cfgSaved = true
			}
		}
	}

	clearScreen()
	setIsSplashScreen(prevSplash)
	if prevSplash == 0 {
		halConsoleSetCursorVis(1)
		renderAllLines()
	}
}

func showMemInfoScreen() {
	prevSplash := getIsSplashScreen()
	setIsSplashScreen(1)
	halConsoleSetCursorVis(0)

	lines := []string{
		"          SE - Extended Memory Map",
		"",
		"       Free Virtual Slots: 4096",
		"       Free Document Buffer: 512 KB",
		"",
		"          Press any key to continue",
	}

	for {
		renderCenteredTextBlock(lines, 46)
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
