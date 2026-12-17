# GE2E speaker-encoder weights (from Resemblyzer 0.1.4)

`ge2e_weights.npz` holds the pretrained weights of the speaker encoder that
`services/voice_auth.py` uses, as plain float32 arrays. The runtime
(`services/speaker_encoder.py`) runs the network in NumPy, so the API image no
longer needs PyTorch (about 800 MB) or the Resemblyzer package.

- Source: `resemblyzer/pretrained.pt` from Resemblyzer 0.1.4
  (https://github.com/resemble-ai/Resemblyzer), Apache License 2.0, copied
  here as `LICENSE`. Only the `model_state` weights are kept; the checkpoint's
  training state is not.
- Source file sha256: `39373b86598fa3da9fcddee6142382efe09777e8d37dc9c0561f41f0070f134e`
- `ge2e_weights.npz` sha256: `88c9f45e91ab8e672a55c2d54bc072a05f7b37b1729a7d73b1db4839d706e863`
  (checked at load; see `services/speaker_encoder.py`).
- Conversion: `torch.load(pretrained.pt)["model_state"]`, each tensor saved as
  float32 under its state-dict key with `.` replaced by `__`. Nothing else was
  changed, so embeddings equal the original model's within float32 rounding
  (`tests/test_speaker_encoder.py` checks this against the original model
  wherever it is installed).
