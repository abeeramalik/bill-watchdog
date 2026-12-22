"""Meter-reading CNN: read the digits on an LCD energy-meter display and compare them with the
present reading printed on the bill (a wrong or estimated reading is a real cause of overbilling).

  synth.py   makes synthetic LCD digit images (the training data; no real person's bill is used)
  train.py   trains the CNN with TensorFlow/Keras (run it on Colab or any machine with TensorFlow)
  cnn.py     runs the trained CNN with NumPy only (no TensorFlow needed to use the app)
  locate.py  finds the digit strip in a bill page or a photo of the meter
  reading.py puts it together and compares with the billed reading
"""
