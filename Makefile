# gothi-wardrive: a module for gothi (apps/n900-gothi) that records Wi-Fi networks with their GPS position. Targets and conventions: ../../mk/app.mk
override APP := gothi-wardrive
VERSION ?= 0.4.0
REV     ?= 1maemo1
include ../../mk/app.mk

# the sources are in subdirectories, which the stamps of app.mk do not look at
$(ROOT)/build/stamps/gothi-wardrive-$(VERSION).built $(ROOT)/build/stamps/gothi-wardrive-$(VERSION)-$(REV).packaged: $(wildcard $(ROOT)/apps/gothi-wardrive/module/*/* $(ROOT)/apps/gothi-wardrive/tests/*.py)
