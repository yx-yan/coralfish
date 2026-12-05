# Coralfish.app: a native window around the local Coralfish server (see Sources/main.swift).
APP_NAME := Coralfish
ROOT     := $(abspath ../..)
BUILD    := build/$(APP_NAME).app
DEST     := $(HOME)/Applications/$(APP_NAME).app

.PHONY: build frontend run install uninstall clean

# The interface the server serves; rebuild after pulling frontend changes.
frontend:
	cd "$(ROOT)/frontend" && npm run build

build/AppIcon.icns: $(ROOT)/assets/logo.svg Sources/make_icon.swift
	mkdir -p build
	swift Sources/make_icon.swift "$<" $@

build: frontend build/AppIcon.icns
	mkdir -p "$(BUILD)/Contents/MacOS" "$(BUILD)/Contents/Resources"
	sed 's|__ROOT__|$(ROOT)|' Resources/Info.plist > "$(BUILD)/Contents/Info.plist"
	cp build/AppIcon.icns "$(BUILD)/Contents/Resources/AppIcon.icns"
	swiftc -O -target arm64-apple-macos14 Sources/main.swift -o "$(BUILD)/Contents/MacOS/$(APP_NAME)"
	codesign --force --sign - "$(BUILD)"

run: build
	open "$(BUILD)"

# Copy the app to ~/Applications (open it from Launchpad, Spotlight or the Dock). ditto replaces the
# bundle's files in place, so no folder is deleted.
install: build
	mkdir -p "$(HOME)/Applications"
	ditto "$(BUILD)" "$(DEST)"
	@echo "Installed $(DEST)"

uninstall:
	@echo "Move $(DEST) to the Trash to remove Coralfish.app (your data stays in $(ROOT)/data)."

clean:
	@echo "Delete desktop/macos/build to clean (it is git-ignored)."
