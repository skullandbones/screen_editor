// config.go - SE.CFG configuration parser and global constants.
// Part of SE.COM / Linux Native Go Profile (se-go).
// Adheres strictly to UI_UX_DESIGN.md and golden SE.COM.

package main

import (
	"fmt"
	"os"
	"strconv"
	"strings"
)

const seVersionStr = "v1.2.3"

const (
	cols80     = 80
	rows24     = 24
	textRows24 = 23
	cols120    = 120
	rows40     = 40
)

const (
	mode80x24  = 0
	mode120x40 = 1
	modeNative = 2
)

const (
	maxLineChars      = 1000
	maxInputLineChars = 1000
	maxFilenameLen    = 256
)

const (
	keyCtrlA = 0x01
	keyCtrlB = 0x02
	keyCtrlC = 0x03
	keyCtrlD = 0x04
	keyCtrlE = 0x05
	keyCtrlF = 0x06
	keyCtrlG = 0x07
	keyTab   = 0x09
	keyCtrlK = 0x0B
	keyCtrlL = 0x0C
	keyEnter = 0x0D
	keyCtrlN = 0x0E
	keyCtrlO = 0x0F
	keyCtrlP = 0x10
	keyCtrlQ = 0x11
	keyCtrlR = 0x12
	keyCtrlS = 0x13
	keyCtrlT = 0x14
	keyCtrlU = 0x15
	keyCtrlV = 0x16
	keyCtrlW = 0x17
	keyCtrlX = 0x18
	keyCtrlY = 0x19
	keyCtrlZ = 0x1A
	keyEsc   = 0x1B
	keyBs    = 0x7F
	keyBsAlt = 0x08

	keyUp    = 0x80
	keyDown  = 0x81
	keyLeft  = 0x82
	keyRight = 0x83
	keyHome  = 0x84
	keyEnd   = 0x85
	keyPgUp  = 0x86
	keyPgDn  = 0x87
	keyDel        = 0x88
	keyIns        = 0x89
	keyShiftUp    = 0x8A
	keyShiftDown  = 0x8B
	keyShiftLeft  = 0x8C
	keyShiftRight = 0x8D
)

const (
	fmtCPM   = 0
	fmtLinux = 1
)

const (
	ramdrvModeOverwrite = 0
	ramdrvModeProtected = 1
	ramdrvModeHibernate = 2
	ramdrvModeDisabled  = 3
)

const (
	pluginModeAutoload = 0
	pluginModeOndemand = 1
	pluginModeDisabled = 2
)

const configFilename = "SE.CFG"

type seConfig struct {
	screenMode   uint8
	tabWidth     uint8
	linesMode    uint8
	ramdriveMode uint8
	pluginMode   uint8
	autoIndent   uint8
	configLoaded uint8
}

var gConfig = seConfig{
	screenMode:   mode80x24,
	tabWidth:     8,
	linesMode:    0,
	ramdriveMode: ramdrvModeProtected,
	pluginMode:   pluginModeAutoload,
	autoIndent:   1,
	configLoaded: 0,
}

func configInitDefaults() {
	gConfig = seConfig{
		screenMode:   mode80x24,
		tabWidth:     8,
		linesMode:    0,
		ramdriveMode: ramdrvModeProtected,
		pluginMode:   pluginModeAutoload,
		autoIndent:   1,
		configLoaded: 0,
	}
}

func configLoadFile(path string) int {
	data, err := os.ReadFile(path)
	if err != nil {
		return -1
	}

	lines := strings.Split(string(data), "\n")
	for _, rawLine := range lines {
		line := strings.TrimSpace(rawLine)
		if line == "" || line[0] == '#' || line[0] == ';' {
			continue
		}
		parts := strings.SplitN(line, "=", 2)
		if len(parts) != 2 {
			continue
		}
		key := strings.ToUpper(strings.TrimSpace(parts[0]))
		val := strings.ToUpper(strings.TrimSpace(parts[1]))

		switch key {
		case "SCREEN", "GEOMETRY":
			if val == "80X24" || val == "0" {
				gConfig.screenMode = mode80x24
			} else if val == "120X40" || val == "1" {
				gConfig.screenMode = mode120x40
			} else if val == "NATIVE" || val == "2" {
				gConfig.screenMode = modeNative
			}
		case "TAB", "TABS", "TAB_WIDTH":
			if val == "4" {
				gConfig.tabWidth = 4
			} else if val == "8" {
				gConfig.tabWidth = 8
			}
		case "LINES", "MAX_LINES":
			if val == "16K" || val == "16384" || val == "0" {
				gConfig.linesMode = 0
			} else if val == "32K" || val == "32768" || val == "1" {
				gConfig.linesMode = 1
			}
		case "RAMDRIVE":
			if val == "OVERWRITE" || val == "OVR" || val == "0" {
				gConfig.ramdriveMode = ramdrvModeOverwrite
			} else if val == "PROTECT" || val == "PROTECTED" ||
				val == "PRESERVE" || val == "PROT" ||
				val == "1" {
				gConfig.ramdriveMode = ramdrvModeProtected
			} else if val == "HIBERNATE" || val == "HIB" ||
				val == "2" {
				gConfig.ramdriveMode = ramdrvModeHibernate
			} else if val == "DISABLE" || val == "DISABLED" ||
				val == "NONE" || val == "OFF" || val == "3" {
				gConfig.ramdriveMode = ramdrvModeDisabled
			}
		case "PLUGIN", "PLUGINS":
			if val == "AUTOLOAD" || val == "AUTO" || val == "0" {
				gConfig.pluginMode = pluginModeAutoload
			} else if val == "ONDEMAND" || val == "DEMAND" ||
				val == "1" {
				gConfig.pluginMode = pluginModeOndemand
			} else if val == "DISABLED" || val == "DISABLE" ||
				val == "OFF" || val == "2" {
				gConfig.pluginMode = pluginModeDisabled
			}
		case "AUTO_INDENT":
			if n, err := strconv.Atoi(val); err == nil {
				if n != 0 {
					gConfig.autoIndent = 1
				} else {
					gConfig.autoIndent = 0
				}
			}
		}
	}
	gConfig.configLoaded = 1
	return 0
}

func configSaveFile(path string) int {
	screenStr := "80X24"
	if gConfig.screenMode == modeNative {
		screenStr = "NATIVE"
	} else if gConfig.screenMode == mode120x40 {
		screenStr = "120X40"
	}

	linesStr := "16K"
	if gConfig.linesMode != 0 {
		linesStr = "32K"
	}

	ramStr := "PROT"
	switch gConfig.ramdriveMode {
	case ramdrvModeOverwrite:
		ramStr = "OVR"
	case ramdrvModeHibernate:
		ramStr = "HIB"
	case ramdrvModeDisabled:
		ramStr = "OFF"
	}

	plugStr := "AUTO"
	switch gConfig.pluginMode {
	case pluginModeOndemand:
		plugStr = "DEMAND"
	case pluginModeDisabled:
		plugStr = "DISABLED"
	}

	content := fmt.Sprintf(
		"SCREEN=%s\r\nTAB=%d\r\nLINES=%s\r\nRAMDRIVE=%s\r\n"+
			"PLUGIN=%s\r\nAUTO_INDENT=%d\r\n",
		screenStr,
		gConfig.tabWidth,
		linesStr,
		ramStr,
		plugStr,
		gConfig.autoIndent,
	)

	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		return -1
	}
	gConfig.configLoaded = 1
	return 0
}

func configLoad() int {
	return configLoadFile(configFilename)
}

func configSave() int {
	return configSaveFile(configFilename)
}
