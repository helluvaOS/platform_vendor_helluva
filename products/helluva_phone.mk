# SPDX-License-Identifier: Apache-2.0
$(call inherit-product, vendor/helluva/products/helluva_common.mk)
$(call inherit-product, vendor/helluva/products/helluva_telephony.mk)

# Settings can show two panes if the user selects a small display size.
PRODUCT_PRODUCT_PROPERTIES += \
    persist.settings.large_screen_opt_for_dp.enabled=true

# gms.mk has the wallpapers, the pictures and the features of the Pixel Tablet. This file replaces them.
ifneq ($(wildcard vendor/gms/gms.mk),)
$(call inherit-product, vendor/gms/phone/phone.mk)
endif
