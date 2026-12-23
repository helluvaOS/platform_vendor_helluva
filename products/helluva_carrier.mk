# SPDX-License-Identifier: Apache-2.0
# The parts for a device with a SIM card: the settings and the access points of the networks. A tablet
# with a modem only for data inherits this file after helluva_tablet.mk. It has no phone app.
$(call inherit-product, $(SRC_TARGET_DIR)/product/telephony_system_ext.mk)

# The access points of AOSP. The carrier settings of vendor/gms replace them. The file of a device wins.
PRODUCT_COPY_FILES += \
    device/sample/etc/apns-full-conf.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/apns-conf.xml

# Mobile data in a foreign network can cost much. The user turns it on.
PRODUCT_PRODUCT_PROPERTIES += \
    ro.com.android.dataroaming=false

ifeq ($(HELLUVA_TETHERING_CHECK),true)
ifeq (,$(and $(wildcard vendor/gms/gms.mk),$(wildcard vendor/google_modules/google_modules.mk),$(filter-out false,$(or $(HELLUVA_GOOGLE_MODULES),true))))
$(error HELLUVA_TETHERING_CHECK needs vendor/gms and the modules in vendor/google_modules)
endif
endif

# If vendor/gms is here, it must have the groups for phones: its overlays name the apps of Google.
ifneq ($(wildcard vendor/gms/gms.mk),)
$(call inherit-product, vendor/gms/phone/carrier.mk)
# The eSIM manager. Set this only for a device with an eSIM and android.hardware.telephony.euicc.xml.
ifeq ($(HELLUVA_EUICC),true)
$(call inherit-product, vendor/gms/phone/euicc.mk)
endif
# Ask the network before the user shares mobile data. The default is off: see README.md.
ifeq ($(HELLUVA_TETHERING_CHECK),true)
$(call inherit-product, vendor/gms/phone/tethering.mk)
endif
endif
