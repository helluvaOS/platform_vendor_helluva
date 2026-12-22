# SPDX-License-Identifier: Apache-2.0
# build/make reads this file for each product, so each setting needs a condition. A plain AOSP
# product must build the same with and without vendor/helluva.

ifneq ($(filter helluvaUpdater,$(PRODUCT_PACKAGES)),)
SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS += vendor/helluva/sepolicy/updater/private
endif
