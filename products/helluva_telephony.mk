# SPDX-License-Identifier: Apache-2.0
# The parts for a device that can make calls and send messages. A tablet with such a modem inherits this
# file after helluva_tablet.mk.
$(call inherit-product, vendor/helluva/products/helluva_carrier.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/telephony_product.mk)

# telephony_product.mk has the phone app, but not the message app.
PRODUCT_PACKAGES += messaging

ifneq ($(wildcard vendor/gms/gms.mk),)
$(call inherit-product, vendor/gms/phone/telephony.mk)
endif
