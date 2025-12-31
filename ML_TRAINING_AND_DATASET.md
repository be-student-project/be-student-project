# Machine Learning Training and Dataset Generation

This document describes how to generate historical data for the simulator and how to train the anomaly detection model.

## Historical Dataset Generation

The historical dataset is generated using the simulator in a high-speed mode. This dataset is used to train the machine learning models.

### Generation Script

The generation process is handled by the `simulator/scripts/gen_history.sh` script. This script runs the `historical_generator.py` inside the simulator container.

**Script Path:** `simulator/scripts/gen_history.sh`

### Usage

To generate the historical dataset, usage of the provided docker-compose configuration is recommended.

```bash
docker compose -f compose.gen.history.yml up --build
```

### Environment Variables

The generation process is controlled by the following environment variables:

- **HIST_FORCE_REGEN**: Set to `true` to force regeneration of the dataset even if it already exists. Default is `false`.
- **HIST_EQUIP**: Number of machines to simulate. Default is `1`.
- **HIST_INTERVAL**: Simulation step interval in seconds. Default is `1.0`.
- **HIST_STEPS**: Number of simulation steps to generate. Default is `7200` (2 hours at 1Hz).
- **HIST_LOGFILE**: Path to the output CSV file. Default is `/data/sim_history.csv`.

### Output

The generated dataset is saved to `data/hist_with_anoms.csv` (or the path specified by `outfile` in the script/environment).

## Model Training

The anomaly detection model (LSTM Autoencoder) is trained using the generated historical data.

### Training Script

The training process is managed by the `insight-backend/scripts/train_wrapper.sh` script. This script checks for an existing model and initiates the training process if necessary or forced.

**Script Path:** `insight-backend/scripts/train_wrapper.sh`

### Usage

To train the model, usage of the provided docker-compose configuration is recommended.

```bash
docker compose -f compose.train.yml up --build
```

### Environment Variables

- **TRAIN_FORCE**: Set to `true` to force retraining of the model even if `lstm_ae.pt` already exists. Default is `false`.

### Process

1.  The script checks if `models/lstm_ae.pt` exists.
2.  If the model exists and `TRAIN_FORCE` is not `true`, training is skipped.
3.  Otherwise, it runs `python -m training.train` with the provided arguments.
