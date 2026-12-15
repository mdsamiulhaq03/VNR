"""Automatic character portraits from three sources, best first: the speaker's sprite
drawn by a Ren'Py game, the game's own image files, and screenshots of the window with
the interface masked out. Every candidate is scored; only clean pictures of the
certain speaker are kept. Nothing here imports Qt.

  models               shared types (requests, results, quality policy)
  ui_detector          the exclusion mask (dialogue / name boxes, menus, text)
  cropper              square crops around a face, clear of the mask
  quality_validator    the 0-100 score and mandatory failures
  renpy_extractor      the sprite path (hook v9+)
  asset_extractor      the game-files path (loose files and .rpa archives)
  screenshot_extractor multi-frame screenshots
  segmenter            optional character cut-out model
  capture_pipeline     the order of the sources, retries and the save rule
"""
