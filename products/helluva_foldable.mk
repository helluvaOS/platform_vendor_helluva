# SPDX-License-Identifier: Apache-2.0
# A phone with a large inner display. Settings shows two panes, and has one switch for the automatic
# rotation of each display. The device tree has the fold states: see README.md.
$(call inherit-product, $(SRC_TARGET_DIR)/product/large_screen_foldable_common.mk)
$(call inherit-product, vendor/helluva/products/helluva_phone.mk)

# The rules for apps that support only one orientation, and more than one user
PRODUCT_PACKAGES += \
    helluvaLargeScreenOverlay \
    helluvaLargeScreenSystemUIOverlay
