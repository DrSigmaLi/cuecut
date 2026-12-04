# Remotion example

```bash
cd examples/remotion
npm install
python ../make_demo.py .                # narration.wav and cut.srt for the waveform and the lines
python -m cuecut serve . --open    # run from the repository root: python -m cuecut serve examples/remotion
```

`Review.tsx` exports the component, `fps`, `width`, `height` and `durationInFrames`; `props.json` is its input.
Edit a card's text in `props.json` and the open page shows it at the same frame; edit `Review.tsx` and the bundle is
rebuilt and the player remounted.
