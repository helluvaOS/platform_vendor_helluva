# Qcom-specific bits
ifeq ($(BOARD_USES_QCOM_HARDWARE),true)
include vendor/helluva/config/BoardConfigQcom.mk
endif

# Soong
include vendor/helluva/config/BoardConfigSoong.mk
