source ~/zephyr-venv/bin/activate
export ZEPHYR_BASE=~/zephyrproject/zephyr
rm -rf build
west build -b stm32f3_disco@E -t flash
