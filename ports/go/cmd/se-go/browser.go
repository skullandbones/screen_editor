// browser.go - Tier 1 Full-Screen File Open, Insert, Save, and Save Block.
// Part of SE.COM / Linux Native Go Profile (se-go).
// Adheres strictly to UI_UX_DESIGN.md Section 7.5-7.10 and golden SE.COM.

package main

import (
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
)

const (
	browserModeOpen      = 0
	browserModeSave      = 1
	browserModeInsert    = 2
	browserModeSaveBlock = 3
	browserModeLoadPlugin = 4
)

const maxBrowserFiles = 256

type browserState struct {
	targetLine int
	mu         sync.Mutex
}

var gBrowser browserState

func getBrowserTargetLine() int {
	gBrowser.mu.Lock()
	defer gBrowser.mu.Unlock()
	return gBrowser.targetLine
}

func setBrowserTargetLine(line int) {
	gBrowser.mu.Lock()
	defer gBrowser.mu.Unlock()
	gBrowser.targetLine = line
}

func splitFilenameAndLine(input string) (string, int) {
	colon := strings.LastIndexByte(input, ':')
	if colon > 0 && colon+1 < len(input) {
		suffix := input[colon+1:]
		if n, err := strconv.Atoi(suffix); err == nil && n > 0 {
			return input[:colon], n
		}
	}
	return input, 0
}

func matchWildcard(pattern, text []byte) bool {
	pi := 0
	ti := 0
	starP := -1
	starT := 0

	for ti < len(text) {
		matchCh := false
		if pi < len(pattern) {
			if pattern[pi] == '?' {
				matchCh = true
			} else {
				pStr := string(pattern[pi : pi+1])
				tStr := string(text[ti : ti+1])
				matchCh = strings.EqualFold(pStr, tStr)
			}
		}
		if matchCh {
			pi++
			ti++
		} else if pi < len(pattern) && pattern[pi] == '*' {
			starP = pi
			pi++
			starT = ti
		} else if starP != -1 {
			pi = starP + 1
			starT++
			ti = starT
		} else {
			return false
		}
	}
	for pi < len(pattern) && pattern[pi] == '*' {
		pi++
	}
	return pi == len(pattern)
}

func isFilterSpec(input string) bool {
	if input == "" {
		return false
	}
	if strings.ContainsAny(input, "*?") {
		return true
	}
	if len(input) == 2 && input[1] == ':' {
		return true
	}
	if len(input) >= 2 && len(input) <= 3 && input[len(input)-1] == ':' {
		for i := 0; i < len(input)-1; i++ {
			if input[i] < '0' || input[i] > '9' {
				return false
			}
		}
		return true
	}
	return false
}

func scanFilteredFiles(dirPath, filterSpec string) []string {
	targetDir := dirPath
	if targetDir == "" {
		targetDir = "."
	}
	entries, err := os.ReadDir(targetDir)
	if err != nil {
		return nil
	}

	var dirs []string
	var files []string

	absTarget, _ := filepath.Abs(targetDir)
	isRoot := absTarget == "/"

	if !isRoot {
		dirs = append(dirs, "../")
	}

	for _, e := range entries {
		name := e.Name()
		if strings.HasPrefix(name, ".") {
			continue
		}
		if e.IsDir() {
			dirs = append(dirs, name+"/")
		} else {
			files = append(files, name)
		}
	}

	sort.Slice(dirs, func(i, j int) bool {
		if dirs[i] == "../" {
			return true
		}
		if dirs[j] == "../" {
			return false
		}
		return strings.ToLower(dirs[i]) < strings.ToLower(dirs[j])
	})
	sort.Slice(files, func(i, j int) bool {
		return strings.ToLower(files[i]) < strings.ToLower(files[j])
	})

	var rawList []string
	for _, d := range dirs {
		if len(rawList) >= maxBrowserFiles {
			break
		}
		rawList = append(rawList, d)
	}
	for _, f := range files {
		if len(rawList) >= maxBrowserFiles {
			break
		}
		rawList = append(rawList, f)
	}

	pat := filterSpec
	for {
		idx := strings.IndexByte(pat, ':')
		if idx < 0 {
			break
		}
		pat = pat[idx+1:]
	}
	if pat == "" || pat == "*.*" || pat == "*" {
		return rawList
	}

	patBytes := []byte(pat)
	var filtered []string
	for _, name := range rawList {
		if name == "../" || strings.HasSuffix(name, "/") ||
			matchWildcard(patBytes, []byte(name)) {
			filtered = append(filtered, name)
		}
	}
	return filtered
}

func repositionHlOn(
	targetName string,
	files []string,
	gridSel, curPage *int,
	pageItems int,
	focusGrid *bool,
	inputBuf *[]byte,
	inputPos *int,
) {
	if len(files) == 0 {
		*gridSel = 0
		*curPage = 0
		*focusGrid = false
		*inputBuf = nil
		*inputPos = 0
		return
	}
	found := -1
	if targetName != "" {
		for i, f := range files {
			if f == targetName {
				found = i
				break
			}
		}
	}
	if found >= 0 {
		*gridSel = found
	} else if *gridSel >= len(files) {
		*gridSel = len(files) - 1
	}
	if pageItems > 0 {
		*curPage = *gridSel / pageItems
	} else {
		*curPage = 0
	}
	*focusGrid = true
	*inputBuf = []byte(files[*gridSel])
	*inputPos = len(*inputBuf)
}

func browserLinuxDelete(
	currentDir, filterSpec string,
	files *[]string,
	gridSel, curPage *int,
	pageItems int,
	focusGrid *bool,
	inputBuf *[]byte,
	inputPos *int,
) {
	if *gridSel >= len(*files) {
		return
	}
	entryName := (*files)[*gridSel]
	if entryName == "../" {
		return
	}

	if strings.HasSuffix(entryName, "/") {
		msg1 := fmt.Sprintf(" Delete directory: %s?", entryName)
		if modalConfirm50x7(
			"Delete Directory",
			msg1,
			"Directory must be empty. Cannot be undone.",
		) != modalResYes {
			return
		}
		cleanName := strings.TrimSuffix(entryName, "/")
		fullPath := filepath.Join(currentDir, cleanName)
		if err := os.Remove(fullPath); err != nil {
			modalAlert(
				"Directory Deletion Failed",
				"Directory is not empty or access denied.",
				"",
			)
			return
		}
	} else {
		msg1 := fmt.Sprintf(" Delete file: %s?", entryName)
		if modalConfirm50x7(
			"Delete File",
			msg1,
			"This action is permanent and cannot be undone.",
		) != modalResYes {
			return
		}
		fullPath := filepath.Join(currentDir, entryName)
		if err := os.Remove(fullPath); err != nil {
			modalAlert(
				"File Deletion Failed",
				"File is read-only or access denied.",
				"",
			)
			return
		}
	}

	*files = scanFilteredFiles(currentDir, filterSpec)
	repositionHlOn(
		"", *files, gridSel, curPage, pageItems,
		focusGrid, inputBuf, inputPos,
	)
}

func browserLinuxRename(
	currentDir, filterSpec string,
	files *[]string,
	gridSel, curPage *int,
	pageItems int,
	focusGrid *bool,
	inputBuf *[]byte,
	inputPos *int,
) {
	if *gridSel >= len(*files) {
		return
	}
	entryName := (*files)[*gridSel]
	if entryName == "../" {
		return
	}

	if strings.HasSuffix(entryName, "/") {
		origName := strings.TrimSuffix(entryName, "/")
		editBuf := origName
		desc := fmt.Sprintf(
			" Enter new name for directory '%s'", origName,
		)
		if modalPromptInput50x7(
			"Rename Directory",
			desc,
			"| New name: [",
			"| [Enter]=Rename                [ESC]=Cancel     |",
			&editBuf,
			256,
		) != modalResYes {
			return
		}
		if editBuf == "" || editBuf == origName {
			return
		}
		oldPath := filepath.Join(currentDir, origName)
		newPath := filepath.Join(currentDir, editBuf)
		if _, err := os.Stat(newPath); err == nil {
			if modalConfirm50x7(
				"Overwrite Directory",
				" Directory already exists. Overwrite?",
				"Existing contents will be replaced.",
			) != modalResYes {
				return
			}
		}
		if err := os.Rename(oldPath, newPath); err != nil {
			modalAlert(
				"Directory Rename Failed",
				"Target exists, read-only, or access denied.",
				"",
			)
			return
		}
		finalEntry := editBuf + "/"
		*files = scanFilteredFiles(currentDir, filterSpec)
		repositionHlOn(
			finalEntry, *files, gridSel, curPage, pageItems,
			focusGrid, inputBuf, inputPos,
		)
	} else {
		editBuf := entryName
		desc := fmt.Sprintf(" Enter new filename for '%s'", entryName)
		if modalPromptInput50x7(
			"Rename File",
			desc,
			"| New name: [",
			"| [Enter]=Rename                [ESC]=Cancel     |",
			&editBuf,
			256,
		) != modalResYes {
			return
		}
		if editBuf == "" || editBuf == entryName {
			return
		}
		oldPath := filepath.Join(currentDir, entryName)
		newPath := filepath.Join(currentDir, editBuf)
		if _, err := os.Stat(newPath); err == nil {
			if modalConfirm50x7(
				"Overwrite File",
				" File already exists. Overwrite?",
				"Existing file contents will be lost",
			) != modalResYes {
				return
			}
		}
		if err := os.Rename(oldPath, newPath); err != nil {
			modalAlert(
				"File Rename Failed",
				"Target exists, read-only, or access denied.",
				"",
			)
			return
		}
		*files = scanFilteredFiles(currentDir, filterSpec)
		repositionHlOn(
			editBuf, *files, gridSel, curPage, pageItems,
			focusGrid, inputBuf, inputPos,
		)
	}
}

func browserLinuxCopy(
	currentDir, filterSpec string,
	files *[]string,
	gridSel, curPage *int,
	pageItems int,
	focusGrid *bool,
	inputBuf *[]byte,
	inputPos *int,
) {
	if *gridSel >= len(*files) {
		return
	}
	entryName := (*files)[*gridSel]
	if entryName == "../" || strings.HasSuffix(entryName, "/") {
		return
	}

	defaultDest := entryName
	if dot := strings.LastIndexByte(entryName, '.'); dot > 0 {
		defaultDest = entryName[:dot] + ".BAK"
	} else {
		defaultDest = entryName + ".BAK"
	}

	if modalPromptInput50x7(
		"Copy File",
		" Enter destination copy filename",
		"| Copy to:  [",
		"| [Enter]=Copy                  [ESC]=Cancel     |",
		&defaultDest,
		256,
	) != modalResYes {
		return
	}
	if defaultDest == "" {
		return
	}

	srcPath := filepath.Join(currentDir, entryName)
	dstPath := filepath.Join(currentDir, defaultDest)
	if srcPath == dstPath {
		return
	}

	if _, err := os.Stat(dstPath); err == nil {
		if modalConfirm50x7(
			"Overwrite File",
			" File already exists. Overwrite?",
			"Existing file contents will be lost",
		) != modalResYes {
			return
		}
	}

	srcFile, err := os.Open(srcPath)
	if err != nil {
		modalAlert(
			"File Copy Failed",
			"Disk full, read-only, or access denied.",
			"",
		)
		return
	}
	defer srcFile.Close()

	dstFile, err := os.Create(dstPath)
	if err != nil {
		modalAlert(
			"File Copy Failed",
			"Disk full, read-only, or access denied.",
			"",
		)
		return
	}

	_, copyErr := io.Copy(dstFile, srcFile)
	dstFile.Close()
	if copyErr != nil {
		os.Remove(dstPath)
		modalAlert(
			"File Copy Failed",
			"Disk full, read-only, or access denied.",
			"",
		)
		return
	}

	*files = scanFilteredFiles(currentDir, filterSpec)
	repositionHlOn(
		defaultDest, *files, gridSel, curPage, pageItems,
		focusGrid, inputBuf, inputPos,
	)
}

func browserLinuxNewDir(
	currentDir, filterSpec string,
	files *[]string,
	gridSel, curPage *int,
	pageItems int,
	focusGrid *bool,
	inputBuf *[]byte,
	inputPos *int,
) {
	dirBuf := ""
	if modalPromptInput50x7(
		"Create Directory",
		" Enter new directory name to create",
		"| Directory: [",
		"| [Enter]=Create                [ESC]=Cancel     |",
		&dirBuf,
		256,
	) != modalResYes {
		return
	}
	if dirBuf == "" {
		return
	}

	fullPath := filepath.Join(currentDir, dirBuf)
	if err := os.Mkdir(fullPath, 0755); err != nil {
		modalAlert(
			"Create Directory Failed",
			"Directory exists, invalid name, or access denied.",
			"",
		)
		return
	}

	finalEntry := dirBuf + "/"
	*files = scanFilteredFiles(currentDir, filterSpec)
	repositionHlOn(
		finalEntry, *files, gridSel, curPage, pageItems,
		focusGrid, inputBuf, inputPos,
	)
}

func renderBrowserPrompt(
	promptRow uint8,
	leftPad int,
	boxWidth int,
	mode uint8,
	inputBuf []byte,
	inputPos int,
	focusGrid bool,
) {
	promptTxt := "Enter filename to open:"
	switch mode {
	case browserModeLoadPlugin:
		promptTxt = "Load Plugin (.so):"
	case browserModeSave, browserModeSaveBlock:
		promptTxt = "Enter filename to save:"
	case browserModeInsert:
		promptTxt = "Enter filename to insert:"
	}

	scrollOff := 0
	if inputPos >= boxWidth {
		scrollOff = inputPos - boxWidth + 1
	}

	var boxBuilder strings.Builder
	for i := 0; i < boxWidth; i++ {
		idx := scrollOff + i
		if idx < len(inputBuf) {
			boxBuilder.WriteByte(inputBuf[idx])
		} else {
			boxBuilder.WriteByte(' ')
		}
	}
	boxStr := boxBuilder.String()

	modeHint := "]  [TAB]=Select File          "
	if focusGrid {
		modeHint = "]  [TAB]=Edit Name  [Enter]=OK"
	}

	halConsoleLocate(promptRow, 1)
	halConsolePutc('~')
	for i := 0; i < leftPad; i++ {
		halConsolePutc(' ')
	}
	halConsoleSetAttr(attrInverse)
	halConsolePuts(promptTxt)
	halConsoleSetAttr(attrNormal)
	halConsolePuts(" [")
	halConsolePuts(boxStr)
	halConsolePuts(modeHint)
	halConsoleClearEol()

	if focusGrid {
		halConsoleSetCursorVis(0)
	} else {
		promptCol := leftPad + len(promptTxt) + 4 +
			(inputPos - scrollOff)
		halConsoleLocate(promptRow, uint8(promptCol))
		halConsoleSetCursorVis(1)
	}
}

func runBrowserDialog(mode uint8, defaultName string) string {
	prevSplash := getIsSplashScreen()
	setIsSplashScreen(1)
	defer setIsSplashScreen(prevSplash)

	currentDir, err := os.Getwd()
	if err != nil {
		currentDir = "."
	}
	filterSpec := "*.*"
	if mode == browserModeLoadPlugin {
		filterSpec = "*.so"
	}
	files := scanFilteredFiles(currentDir, filterSpec)
	setBrowserTargetLine(0)

	var inputBuf []byte
	if mode == browserModeSave {
		initName := defaultName
		if initName == "" {
			gBuf.mu.Lock()
			initName = gBuf.currentFilename
			gBuf.mu.Unlock()
		}
		if initName != "" {
			copyLen := len(initName)
			if copyLen > maxFilenameLen-1 {
				copyLen = maxFilenameLen - 1
			}
			inputBuf = []byte(initName[:copyLen])
		}
	}
	inputPos := len(inputBuf)

	curPage := 0
	gridSel := 0
	focusGrid := false
	needFullRender := true

	var savedPromptRow uint8 = 20
	savedLeftPad := 2
	savedBoxWidth := 20

	titlePrefix := "OPEN FILE"
	switch mode {
	case browserModeLoadPlugin:
		titlePrefix = "LOAD PLUGIN"
	case browserModeSave:
		titlePrefix = "SAVE FILE"
	case browserModeSaveBlock:
		titlePrefix = "SAVE BLOCK"
	case browserModeInsert:
		titlePrefix = "INSERT FILE"
	}

	for {
		activeRows, activeCols := getActiveDims()
		ruleWidth := int(activeCols) - 2
		if ruleWidth < 78 {
			ruleWidth = 78
		}

		numCols := 5
		colWidth := 15
		if activeCols >= 160 {
			numCols = (ruleWidth - 2) / 20
			if numCols > 10 {
				numCols = 10
			}
			if numCols < 5 {
				numCols = 5
			}
			colWidth = (ruleWidth - 2) / numCols
		} else if activeCols >= 120 {
			numCols = 7
			colWidth = (ruleWidth - 2) / 7
			if colWidth < 16 {
				colWidth = 16
			}
		} else if activeCols >= 100 {
			numCols = 5
			colWidth = (ruleWidth - 2) / 5
		}

		gridW := numCols * colWidth
		leftPad := 2
		if ruleWidth > gridW {
			leftPad = (ruleWidth - gridW) / 2
			if leftPad < 2 {
				leftPad = 2
			}
		}

		maxRows := 12
		if activeRows > 26 {
			maxRows = int(activeRows) - 12
		}
		gridRows := maxRows
		if activeRows >= 40 && maxRows < 28 {
			gridRows = 28
		}
		pageItems := numCols * gridRows

		totalPages := 1
		if len(files) > 0 {
			totalPages = (len(files) + pageItems - 1) / pageItems
		}
		if curPage >= totalPages {
			curPage = totalPages - 1
		}

		promptTxt := "Enter filename to open:"
		switch mode {
		case browserModeLoadPlugin:
			promptTxt = "Load Plugin (.so):"
		case browserModeSave, browserModeSaveBlock:
			promptTxt = "Enter filename to save:"
		case browserModeInsert:
			promptTxt = "Enter filename to insert:"
		}
		boxCol := leftPad + len(promptTxt) + 4
		availBox := int(activeCols) - (boxCol + 32)
		boxWidth := availBox
		if boxWidth < 20 {
			boxWidth = 20
		}
		if boxWidth > 45 {
			boxWidth = 45
		}

		doubleRule := strings.Repeat("=", ruleWidth)
		singleRule := strings.Repeat("-", ruleWidth)

		if needFullRender {
			for r := uint8(1); r < activeRows; r++ {
				halConsoleLocate(r, 1)
				halConsolePutc('~')
				halConsoleClearEol()
			}

			pageStart := curPage * pageItems
			pageFilesCount := len(files) - pageStart
			if pageFilesCount < 0 {
				pageFilesCount = 0
			}
			if pageFilesCount > pageItems {
				pageFilesCount = pageItems
			}

			actualGridRows := 0
			if pageFilesCount > 0 {
				actualGridRows =
					(pageFilesCount + numCols - 1) / numCols
			}
			fileAreaRows := 2
			if pageFilesCount > 0 {
				fileAreaRows = actualGridRows + 1
			}

			isSave := mode == browserModeSave ||
				mode == browserModeSaveBlock
			promptRows := 3
			if totalPages >= 2 {
				promptRows++
			}
			if isSave {
				promptRows++
			}
			bodyRows := fileAreaRows + promptRows
			availR := int(activeRows) - (4 + bodyRows)
			if availR < 0 {
				availR = 0
			}
			topPad := availR / 2

			for r := 1; r <= topPad; r++ {
				halConsoleLocate(uint8(r), 1)
				halConsolePutc('~')
				halConsoleClearEol()
			}

			curRow := uint8(topPad + 1)
			halConsoleLocate(curRow, 1)
			halConsolePutc('~')
			halConsolePuts(doubleRule)
			halConsoleClearEol()
			curRow++

			halConsoleLocate(curRow, 1)
			halConsolePutc('~')
			titleFull := fmt.Sprintf(
				"%s (DIRECTORY - %s)",
				titlePrefix, currentDir,
			)
			title := titleFull
			if len(titleFull) > ruleWidth-4 {
				title = titleFull[:ruleWidth-8] + "...)"
			}
			titleSpaces := 1
			if int(activeCols) > len(title)+2 {
				titleSpaces = ((int(activeCols) - len(title)) /
					2) - 1
				if titleSpaces < 1 {
					titleSpaces = 1
				}
			}
			for i := 0; i < titleSpaces; i++ {
				halConsolePutc(' ')
			}
			halConsolePuts(title)
			halConsoleClearEol()
			curRow++

			halConsoleLocate(curRow, 1)
			halConsolePutc('~')
			halConsolePuts(doubleRule)
			halConsoleClearEol()
			curRow++

			if pageFilesCount == 0 {
				halConsoleLocate(curRow, 1)
				halConsolePutc('~')
				for i := 0; i < leftPad; i++ {
					halConsolePutc(' ')
				}
				halConsolePuts("[No files found in directory]")
				halConsoleClearEol()
				curRow++
			} else {
				for gr := 0; gr < actualGridRows; gr++ {
					renderGridRow(
						curRow,
						leftPad,
						pageStart,
						pageFilesCount,
						gr,
						numCols,
						colWidth,
						files,
						focusGrid,
						gridSel,
					)
					curRow++
				}
			}

			halConsoleLocate(curRow, 1)
			halConsolePutc('~')
			halConsoleClearEol()
			curRow++

			halConsoleLocate(curRow, 1)
			halConsolePutc('~')
			halConsolePuts(singleRule)
			halConsoleClearEol()
			curRow++

			if totalPages >= 2 {
				halConsoleLocate(curRow, 1)
				halConsolePutc('~')
				for i := 0; i < leftPad; i++ {
					halConsolePutc(' ')
				}
				pageStr := fmt.Sprintf(
					"[Page %d/%d]  <PgUp>/<PgDn>=Page",
					curPage+1, totalPages,
				)
				halConsolePuts(pageStr)
				halConsoleClearEol()
				curRow++
			}

			if isSave {
				halConsoleLocate(curRow, 1)
				halConsolePutc('~')
				for i := 0; i < leftPad; i++ {
					halConsolePutc(' ')
				}
				gBuf.mu.Lock()
				fmtVal := gBuf.fileFormat
				gBuf.mu.Unlock()
				fmtLbl := "CP/M"
				if fmtVal == fmtLinux {
					fmtLbl = "Linux"
				}
				guide := fmt.Sprintf(
					"Format: [%s]   [^F]=Toggle Format",
					fmtLbl,
				)
				halConsolePuts(guide)
				halConsoleClearEol()
				curRow++
			}

			halConsoleLocate(curRow, 1)
			halConsolePutc('~')
			for i := 0; i < leftPad; i++ {
				halConsolePutc(' ')
			}
			if focusGrid {
				halConsolePuts(
					"[ESC]=Cancel [D]=Del [R]=Ren " +
						"[C]=Copy [N]=NewDir ",
				)
				if totalPages >= 2 {
					halConsolePuts("<PgUp>/<PgDn>")
				} else {
					halConsolePuts("Enter [path/]")
				}
			} else {
				halConsolePuts(
					"[ESC]=Cancel  " +
						"Enter [path/][pattern] " +
						"to list " +
						"(e.g. src/, *.c, *.txt)",
				)
			}
			halConsoleClearEol()
			curRow++

			savedPromptRow = curRow
			savedLeftPad = leftPad
			savedBoxWidth = boxWidth

			renderBrowserPrompt(
				savedPromptRow,
				savedLeftPad,
				savedBoxWidth,
				mode,
				inputBuf,
				inputPos,
				focusGrid,
			)

			botLimit := int(activeRows)
			for r := int(savedPromptRow) + 1; r < botLimit; r++ {
				halConsoleLocate(uint8(r), 1)
				halConsolePutc('~')
				halConsoleClearEol()
			}

			renderStatusBar()
			needFullRender = false
		}

		k := halKeyboardWaitKey()
		if k == 0 {
			continue
		}

		if k == keyEsc {
			halConsoleSetCursorVis(1)
			return ""
		}

		isSave := mode == browserModeSave ||
			mode == browserModeSaveBlock
		if isSave && k == keyCtrlF {
			gBuf.mu.Lock()
			if gBuf.fileFormat == fmtCPM {
				gBuf.fileFormat = fmtLinux
			} else {
				gBuf.fileFormat = fmtCPM
			}
			gBuf.mu.Unlock()
			needFullRender = true
			continue
		}

		if k == keyPgUp || k == keyCtrlU {
			if curPage > 0 {
				curPage--
				gridSel = curPage * pageItems
				needFullRender = true
			}
			continue
		}
		if k == keyPgDn || k == keyCtrlV {
			if curPage+1 < totalPages {
				curPage++
				gridSel = curPage * pageItems
				needFullRender = true
			}
			continue
		}

		if k == keyTab {
			if len(files) > 0 {
				focusGrid = !focusGrid
				if focusGrid {
					pageStart := curPage * pageItems
					maxIdx := pageStart + pageItems
					if gridSel < pageStart ||
						gridSel >= maxIdx ||
						gridSel >= len(files) {
						gridSel = pageStart
					}
					inputBuf = []byte(files[gridSel])
					inputPos = len(inputBuf)
				}
				needFullRender = true
			}
			continue
		}

		if focusGrid {
			if k == 'd' || k == 'D' || k == keyDel {
				browserLinuxDelete(
					currentDir, filterSpec,
					&files, &gridSel, &curPage,
					pageItems, &focusGrid,
					&inputBuf, &inputPos,
				)
				needFullRender = true
				continue
			} else if k == 'r' || k == 'R' {
				browserLinuxRename(
					currentDir, filterSpec,
					&files, &gridSel, &curPage,
					pageItems, &focusGrid,
					&inputBuf, &inputPos,
				)
				needFullRender = true
				continue
			} else if k == 'c' || k == 'C' {
				browserLinuxCopy(
					currentDir, filterSpec,
					&files, &gridSel, &curPage,
					pageItems, &focusGrid,
					&inputBuf, &inputPos,
				)
				needFullRender = true
				continue
			} else if k == 'n' || k == 'N' {
				browserLinuxNewDir(
					currentDir, filterSpec,
					&files, &gridSel, &curPage,
					pageItems, &focusGrid,
					&inputBuf, &inputPos,
				)
				needFullRender = true
				continue
			}

			prevSel := gridSel
			if k == keyLeft {
				if gridSel > 0 {
					gridSel--
				}
				curPage = gridSel / pageItems
				needFullRender = true
			} else if k == keyRight {
				if gridSel+1 < len(files) {
					gridSel++
				}
				curPage = gridSel / pageItems
				needFullRender = true
			} else if k == keyUp {
				if gridSel >= numCols {
					gridSel -= numCols
				}
				curPage = gridSel / pageItems
				needFullRender = true
			} else if k == keyDown {
				if gridSel+numCols < len(files) {
					gridSel += numCols
				}
				curPage = gridSel / pageItems
				needFullRender = true
			}

			if gridSel != prevSel && gridSel < len(files) {
				inputBuf = []byte(files[gridSel])
				inputPos = len(inputBuf)
			}

			if k == keyEnter {
				selected := files[gridSel]
				if strings.HasSuffix(selected, "/") {
					targetPath := ".."
					if selected != "../" {
						targetPath = strings.TrimSuffix(
							selected, "/",
						)
					}
					nextDir := doChdir(targetPath)
					if nextDir != "" {
						currentDir = nextDir
					}
					files = scanFilteredFiles(
						currentDir, filterSpec,
					)
					curPage = 0
					gridSel = 0
					inputBuf = nil
					if len(files) > 0 {
						inputBuf = []byte(files[0])
						inputPos = len(inputBuf)
					} else {
						inputPos = 0
					}
					needFullRender = true
					continue
				}

				if isSave {
					_, err := os.Stat(selected)
					if err == nil {
						ow := modalConfirmOverwrite(
							selected,
						)
						if ow != modalResYes {
							needFullRender = true
							continue
						}
					}
				}
				halConsoleSetCursorVis(1)
				return selected
			}
			continue
		}

		if k == keyEnter {
			if len(inputBuf) == 0 {
				continue
			}
			entered := string(inputBuf)
			setBrowserTargetLine(0)

			if mode == browserModeOpen {
				baseName, tgtLine := splitFilenameAndLine(
					entered,
				)
				if tgtLine > 0 {
					entered = baseName
					setBrowserTargetLine(tgtLine)
				}
			}

			if isFilterSpec(entered) {
				filterSpec = entered
				files = scanFilteredFiles(
					currentDir, filterSpec,
				)
				curPage = 0
				gridSel = 0
				inputBuf = nil
				inputPos = 0
				needFullRender = true
				continue
			}

			isDir := false
			if strings.HasSuffix(entered, "/") ||
				entered == ".." {
				isDir = true
			} else if fi, err := os.Stat(entered); err == nil &&
				fi.IsDir() {
				isDir = true
			}

			if isDir {
				targetPath := ".."
				if entered != "../" && entered != ".." {
					targetPath = strings.TrimSuffix(
						entered, "/",
					)
				}
				nextDir := doChdir(targetPath)
				if nextDir != "" {
					currentDir = nextDir
				}
				files = scanFilteredFiles(
					currentDir, filterSpec,
				)
				curPage = 0
				gridSel = 0
				inputBuf = nil
				inputPos = 0
				needFullRender = true
				continue
			}

			if mode == browserModeOpen ||
				mode == browserModeInsert ||
				mode == browserModeLoadPlugin {
				resolved := caseInsensitiveResolve(entered)
				if _, err := os.Stat(resolved); err != nil {
					modalFileNotFound(entered)
					needFullRender = true
					continue
				}
			} else if isSave {
				if _, err := os.Stat(entered); err == nil {
					ow := modalConfirmOverwrite(entered)
					if ow != modalResYes {
						needFullRender = true
						continue
					}
				}
			}
			halConsoleSetCursorVis(1)
			return entered
		}

		promptChanged := false

		if k == keyLeft {
			if inputPos > 0 {
				inputPos--
				promptChanged = true
			}
		} else if k == keyRight {
			if inputPos < len(inputBuf) {
				inputPos++
				promptChanged = true
			}
		} else if k == keyHome || k == keyCtrlA {
			inputPos = 0
			promptChanged = true
		} else if k == keyEnd || k == keyCtrlE {
			inputPos = len(inputBuf)
			promptChanged = true
		} else if k == keyUp || k == keyDown {
			if len(files) > 0 {
				focusGrid = true
				needFullRender = true
			}
		} else if k == keyBs {
			if inputPos > 0 {
				inputBuf = append(
					inputBuf[:inputPos-1],
					inputBuf[inputPos:]...,
				)
				inputPos--
				promptChanged = true
			}
		} else if k == keyDel {
			if inputPos < len(inputBuf) {
				inputBuf = append(
					inputBuf[:inputPos],
					inputBuf[inputPos+1:]...,
				)
				promptChanged = true
			}
		} else if k >= 32 && k <= 126 {
			if len(inputBuf)+1 < maxFilenameLen {
				tailPart := append(
					[]byte{k},
					inputBuf[inputPos:]...,
				)
				inputBuf = append(
					inputBuf[:inputPos],
					tailPart...,
				)
				inputPos++
				promptChanged = true
			}
		}

		if promptChanged && !needFullRender {
			renderBrowserPrompt(
				savedPromptRow,
				savedLeftPad,
				savedBoxWidth,
				mode,
				inputBuf,
				inputPos,
				focusGrid,
			)
		}
	}
}

func uiBrowserOpenDialog() string {
	return runBrowserDialog(browserModeOpen, "")
}

func uiBrowserSaveDialog() string {
	return uiBrowserSaveDialogPrefill("")
}

func uiBrowserSaveDialogPrefill(prefill string) string {
	defName := prefill
	if defName == "" {
		gBuf.mu.Lock()
		defName = gBuf.currentFilename
		gBuf.mu.Unlock()
	}
	return runBrowserDialog(browserModeSave, defName)
}

func uiBrowserSaveBlockDialog() string {
	return runBrowserDialog(browserModeSaveBlock, "")
}

func uiBrowserInsertDialog() string {
	return runBrowserDialog(browserModeInsert, "")
}

func uiBrowserLoadPluginDialog() string {
	return runBrowserDialog(browserModeLoadPlugin, "")
}
