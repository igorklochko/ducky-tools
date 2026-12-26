# Adding a keyboard

Each model gets a folder in `keyboards/` for its hardware notes and analysis scripts, and a row in the README.
Name the folder like the QMK keyboard.

Find out these things **without writing to the keyboard**, in this order:

1. The exact model and its USB IDs (`lsusb`). Backlit, RGB and non-backlit versions are different keyboards.
2. The official updater for exactly that model. Run `extract_fw.py` on it. The result is only right if the initial
   stack pointer is in RAM, the vectors point into the image and USB texts are readable. If not, the container
   or the XOR key is different.
3. The MCU, from the peripheral addresses and interrupts in use, or from the chip itself.
4. The application address, from the vector table, and the end of the update area.
5. The update protocol, from the updater and the stock firmware. Compare it with [bootloader.md](bootloader.md).
6. The application marker: whether there is one, where it is and what it contains.
7. The version page that follows each image in the updater.

These are fixed values for the One 2 TKL non-backlit in `ducky_flash.py`: USB IDs, application address, RAM
end, marker, XOR key, known firmware hashes and the version page. A second model needs them stored per
model. The choice must follow the ID the bootloader reports, and an image for one model must be refused on another.

Then test in this order: read-only queries, into the bootloader and back, the model's own stock firmware,
and only then QMK. Know how to get back into the bootloader before flashing QMK.
