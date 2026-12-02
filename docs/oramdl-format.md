# OpenRA Arena Model Format

An `.oramdl` file is a UTF-8 JSON object with exactly four fields and a maximum file size of 256 KiB.

| Field | Value |
| --- | --- |
| `format` | `"openra-ra-policy"` |
| `version` | Integer `1` |
| `architecture` | `"ra-g8-v1"` or `"ra-g8-postcontact-v1"` |
| `tensors` | Object mapping tensor keys to canonical standard Base64 strings |

Each tensor stores contiguous little-endian IEEE 754 float32 elements. A linear weight matrix stores the rows in output-by-input order, matching PyTorch's `nn.Linear.weight` layout. Each bias is a vector of output width. For example, `macro.body.0.weight` has shape 64 × 31 and its bias has 64 elements. Base64 uses the standard alphabet and padding, with no embedded whitespace.

| Module | Input | Hidden layers | Actor outputs |
| --- | ---: | --- | ---: |
| `macro` | 31 | 64, 64 | 10 |
| `tactics` | 72 | 32 | 3 |
| `factory` | 69 | 32 | 2 |
| `terrain` | 69 | 32 | 3 |
| `fog` | 70 | 32 | 3 |
| `postcontact` | 12 | 64, 64 | 3 |

Both architectures have the five modules from `macro` through `fog`. `ra-g8-postcontact-v1` also has `postcontact`.

Keys use `<module>.<layer>.weight` and `<module>.<layer>.bias`. Hidden layers are named `body.0` and, when present, `body.2`. The output layers are named `actor` and `critic`. They take the last hidden layer as input. The actor widths appear in the table. Each critic has one output and is included for faithful weight interchange. Match play uses the actor outputs.

The loader requires every tensor exactly once, with the exact decoded size and finite values. It rejects extra fields and tensors, duplicate JSON keys, unknown versions and architectures, and malformed Base64. The match result includes the SHA-256 of the exact validated file bytes, so two differently formatted exports can have different checksums even if their tensors are equal.
