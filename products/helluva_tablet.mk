# SPDX-License-Identifier: Apache-2.0
HELLUVA_BOOT_ANIMATION_RES ?= 1440
$(call inherit-product, vendor/helluva/products/helluva_common.mk)

# Settings with two panes: the list on the left and the page on the right
$(call inherit-product, $(SRC_TARGET_DIR)/product/large_screen_common.mk)

# More than one user, and the rules for apps that support only one orientation
PRODUCT_PACKAGES += \
    helluvaLargeScreenOverlay \
    helluvaLargeScreenSystemUIOverlay
