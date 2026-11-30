# Recorded-video book-box overlay demo

This demo overlays **saved Gemini detections** on the uploaded recorded video at their matching timestamps. The current sample contains three successful frames (8s, 9s, 10s) from `20261128_173916_1_1.mp4`. The browser displays boxes only near those timestamps; other portions of the video are explicitly unprocessed.

This is a visualisation of real model output, **not continuous live inference**. The existing WebSocket path continues to send sampled frames to Gemini Live for the reference agent's conversation, but that Live stream does not currently return structured book bounding boxes.

## Run

1. Start the app as usual (`python -m uvicorn live_demo.server:app --host 127.0.0.1 --port 4177 --no-proxy-headers`).
2. Open the app and create an intake.
3. Choose **Recorded video** and select the exact source video `20261128_173916_1_1.mp4`.
4. At approximately 8s, 9s and 10s, saved Gemini boxes and labels should appear.

The prediction artifact includes the source video SHA-256. Use the same source recording for this demonstration.

## Known limitations

- Only three timestamps have saved predictions.
- Boxes are axis-aligned because the benchmark response schema currently stores axis-aligned boxes.
- No per-frame inference is triggered by the overlay.
- This does not implement cross-frame identity tracking or unique-book counting.


## Offline playback mode

Recorded-video playback and saved bounding-box overlays run entirely in the browser using a local object URL and `demo_book_detections.json`. This mode does not open a Gemini session or transmit video frames. It therefore works independently of Gemini quota and service availability. The current sample overlay contains saved predictions for timestamps 8, 9 and 10 seconds only.
