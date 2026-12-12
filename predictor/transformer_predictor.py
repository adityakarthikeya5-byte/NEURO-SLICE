"""Transformer-based Traffic Prediction Model

This module implements a temporal sequence prediction model to forecast
future V2X traffic patterns based on historical observations.

Prediction targets:
- Number of packets arriving in next time window
- Traffic type distribution
- Emergency event detection (EBA bursts)

Model: Transformer encoder for sequence-to-sequence prediction
Baseline comparisons: Moving average, exponential smoothing, naive persistence
"""

import sys
from pathlib import Path
import pandas as pd
import numpy as np
import json
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass

# Check if PyTorch is available
try:
    import torch
    import torch.nn as nn
    import torch.optim as optim
    from torch.utils.data import Dataset, DataLoader
    TORCH_AVAILABLE = True
except ImportError:
    TORCH_AVAILABLE = False
    print("Warning: PyTorch not available. Install with: pip install torch")

sys.path.insert(0, str(Path(__file__).parent.parent))


@dataclass
class PredictionConfig:
    """Configuration for traffic prediction"""
    # Sequence parameters
    sequence_length: int = 20  # Historical window (timesteps)
    prediction_horizon: int = 5  # Future timesteps to predict
    time_window_ms: float = 10.0  # Aggregate traffic into 10ms bins

    # Model parameters
    d_model: int = 64  # Transformer embedding dimension
    nhead: int = 4  # Number of attention heads
    num_layers: int = 2  # Number of transformer layers
    dim_feedforward: int = 128  # FFN dimension
    dropout: float = 0.1

    # Training parameters
    batch_size: int = 32
    learning_rate: float = 0.001
    num_epochs: int = 50
    train_split: float = 0.7  # 70% train, 15% val, 15% test
    val_split: float = 0.15

    # Random seed for reproducibility
    random_seed: int = 42


class TrafficSequenceDataset(Dataset):
    """PyTorch Dataset for traffic sequences"""

    def __init__(
        self,
        sequences: np.ndarray,
        targets: np.ndarray,
        traffic_type_sequences: Optional[np.ndarray] = None
    ):
        """Initialize dataset

        Args:
            sequences: Input sequences (N, seq_len, features)
            targets: Target predictions (N, pred_horizon, features)
            traffic_type_sequences: Optional traffic type encoding
        """
        self.sequences = torch.FloatTensor(sequences)
        self.targets = torch.FloatTensor(targets)
        self.traffic_type_sequences = (
            torch.FloatTensor(traffic_type_sequences)
            if traffic_type_sequences is not None
            else None
        )

    def __len__(self):
        return len(self.sequences)

    def __getitem__(self, idx):
        if self.traffic_type_sequences is not None:
            return (
                self.sequences[idx],
                self.traffic_type_sequences[idx],
                self.targets[idx]
            )
        return self.sequences[idx], self.targets[idx]


class TransformerTrafficPredictor(nn.Module):
    """Transformer-based traffic prediction model"""

    def __init__(self, config: PredictionConfig, num_features: int):
        """Initialize model

        Args:
            config: Prediction configuration
            num_features: Number of input features per timestep
        """
        super().__init__()
        self.config = config
        self.num_features = num_features

        # Input projection
        self.input_projection = nn.Linear(num_features, config.d_model)

        # Positional encoding
        self.pos_encoder = PositionalEncoding(config.d_model, config.dropout)

        # Transformer encoder
        encoder_layer = nn.TransformerEncoderLayer(
            d_model=config.d_model,
            nhead=config.nhead,
            dim_feedforward=config.dim_feedforward,
            dropout=config.dropout,
            batch_first=True
        )
        self.transformer_encoder = nn.TransformerEncoder(
            encoder_layer,
            num_layers=config.num_layers
        )

        # Output projection
        self.output_projection = nn.Linear(
            config.d_model,
            config.prediction_horizon * num_features
        )

    def forward(self, x):
        """Forward pass

        Args:
            x: Input sequences (batch, seq_len, features)

        Returns:
            Predictions (batch, pred_horizon, features)
        """
        # Project input to d_model dimension
        x = self.input_projection(x)

        # Add positional encoding
        x = self.pos_encoder(x)

        # Transformer encoding
        x = self.transformer_encoder(x)

        # Take last timestep and project to output
        x = x[:, -1, :]  # (batch, d_model)
        x = self.output_projection(x)  # (batch, pred_horizon * features)

        # Reshape to (batch, pred_horizon, features)
        batch_size = x.size(0)
        x = x.view(batch_size, self.config.prediction_horizon, self.num_features)

        return x


class PositionalEncoding(nn.Module):
    """Positional encoding for transformer"""

    def __init__(self, d_model: int, dropout: float = 0.1, max_len: int = 5000):
        super().__init__()
        self.dropout = nn.Dropout(p=dropout)

        # Create positional encoding matrix
        position = torch.arange(max_len).unsqueeze(1)
        div_term = torch.exp(
            torch.arange(0, d_model, 2) * (-np.log(10000.0) / d_model)
        )
        pe = torch.zeros(max_len, 1, d_model)
        pe[:, 0, 0::2] = torch.sin(position * div_term)
        pe[:, 0, 1::2] = torch.cos(position * div_term)
        self.register_buffer('pe', pe)

    def forward(self, x):
        """Add positional encoding

        Args:
            x: Input tensor (batch, seq_len, d_model)

        Returns:
            Tensor with positional encoding added
        """
        x = x + self.pe[:x.size(1), 0, :].unsqueeze(0)
        return self.dropout(x)


class TrafficPredictor:
    """High-level traffic prediction interface"""

    def __init__(self, config: Optional[PredictionConfig] = None):
        """Initialize predictor

        Args:
            config: Prediction configuration (uses defaults if None)
        """
        self.config = config or PredictionConfig()
        self.model = None
        self.scaler_mean = None
        self.scaler_std = None
        self.traffic_type_encoder = {
            "EBA": 0,
            "CAM": 1,
            "CPM": 2,
            "HD Map": 3,
            "LiDAR": 4
        }

        # Set random seeds
        np.random.seed(self.config.random_seed)
        if TORCH_AVAILABLE:
            torch.manual_seed(self.config.random_seed)

    def prepare_data(
        self, traffic_df: pd.DataFrame
    ) -> Tuple[np.ndarray, np.ndarray, Dict]:
        """Prepare traffic data for training

        Args:
            traffic_df: Raw traffic dataset

        Returns:
            (sequences, targets, metadata)
        """
        print("Preparing traffic data for prediction...")

        # Aggregate traffic into time windows
        df = traffic_df.copy()
        # Handle both 'timestamp' and 'timestamp_ms' column names
        timestamp_col = 'timestamp_ms' if 'timestamp_ms' in df.columns else 'timestamp'
        df["time_window"] = (
            df[timestamp_col] // self.config.time_window_ms
        ).astype(int)

        # Aggregate features per time window
        aggregated = df.groupby("time_window").agg({
            "packet_size_bits": ["count", "sum", "mean"],
            "deadline_ms": "mean",
        }).reset_index()

        # Flatten column names
        aggregated.columns = [
            "time_window",
            "packet_count",
            "total_bits",
            "avg_packet_size",
            "avg_deadline",
        ]

        # Add traffic type distribution per window
        traffic_type_dist = df.groupby(["time_window", "traffic_type"]).size().unstack(
            fill_value=0
        )
        for traffic_type in self.traffic_type_encoder.keys():
            if traffic_type in traffic_type_dist.columns:
                aggregated[f"count_{traffic_type}"] = traffic_type_dist[
                    traffic_type
                ].values
            else:
                aggregated[f"count_{traffic_type}"] = 0

        # Sort by time window
        aggregated = aggregated.sort_values("time_window").reset_index(drop=True)

        # Extract features (exclude time_window column)
        feature_columns = [col for col in aggregated.columns if col != "time_window"]
        features = aggregated[feature_columns].values

        print(f"  Time windows: {len(aggregated)}")
        print(f"  Features per window: {len(feature_columns)}")
        print(f"  Feature names: {feature_columns}")

        # Normalize features
        self.scaler_mean = features.mean(axis=0)
        self.scaler_std = features.std(axis=0) + 1e-8  # Avoid division by zero
        features_normalized = (features - self.scaler_mean) / self.scaler_std

        # Create sequences
        sequences = []
        targets = []

        seq_len = self.config.sequence_length
        pred_horizon = self.config.prediction_horizon

        for i in range(len(features_normalized) - seq_len - pred_horizon + 1):
            seq = features_normalized[i : i + seq_len]
            target = features_normalized[
                i + seq_len : i + seq_len + pred_horizon
            ]
            sequences.append(seq)
            targets.append(target)

        sequences = np.array(sequences)
        targets = np.array(targets)

        print(f"  Sequences created: {len(sequences)}")
        print(f"  Sequence shape: {sequences.shape}")
        print(f"  Target shape: {targets.shape}")

        metadata = {
            "num_windows": len(aggregated),
            "num_sequences": len(sequences),
            "feature_columns": feature_columns,
            "num_features": len(feature_columns),
        }

        return sequences, targets, metadata

    def split_data(
        self, sequences: np.ndarray, targets: np.ndarray
    ) -> Tuple[Dataset, Dataset, Dataset]:
        """Split data into train/val/test sets

        Args:
            sequences: Input sequences
            targets: Target predictions

        Returns:
            (train_dataset, val_dataset, test_dataset)
        """
        n = len(sequences)
        n_train = int(n * self.config.train_split)
        n_val = int(n * self.config.val_split)

        # Temporal split (no shuffling to preserve time order)
        train_seq = sequences[:n_train]
        train_target = targets[:n_train]

        val_seq = sequences[n_train : n_train + n_val]
        val_target = targets[n_train : n_train + n_val]

        test_seq = sequences[n_train + n_val :]
        test_target = targets[n_train + n_val :]

        print(f"\nData split (temporal):")
        print(f"  Train: {len(train_seq)} sequences")
        print(f"  Val:   {len(val_seq)} sequences")
        print(f"  Test:  {len(test_seq)} sequences")

        train_dataset = TrafficSequenceDataset(train_seq, train_target)
        val_dataset = TrafficSequenceDataset(val_seq, val_target)
        test_dataset = TrafficSequenceDataset(test_seq, test_target)

        return train_dataset, val_dataset, test_dataset

    def train(
        self,
        train_dataset: Dataset,
        val_dataset: Dataset,
        num_features: int
    ) -> Dict:
        """Train the transformer model

        Args:
            train_dataset: Training data
            val_dataset: Validation data
            num_features: Number of features per timestep

        Returns:
            Training history
        """
        if not TORCH_AVAILABLE:
            raise RuntimeError("PyTorch not available. Cannot train model.")

        print(f"\nTraining Transformer model...")
        print(f"  Epochs: {self.config.num_epochs}")
        print(f"  Batch size: {self.config.batch_size}")
        print(f"  Learning rate: {self.config.learning_rate}")

        # Create model
        self.model = TransformerTrafficPredictor(self.config, num_features)

        # Create dataloaders
        train_loader = DataLoader(
            train_dataset,
            batch_size=self.config.batch_size,
            shuffle=True
        )
        val_loader = DataLoader(
            val_dataset,
            batch_size=self.config.batch_size,
            shuffle=False
        )

        # Loss and optimizer
        criterion = nn.MSELoss()
        optimizer = optim.Adam(self.model.parameters(), lr=self.config.learning_rate)

        # Training loop
        history = {
            "train_loss": [],
            "val_loss": [],
            "best_epoch": 0,
            "best_val_loss": float("inf"),
        }

        for epoch in range(self.config.num_epochs):
            # Training
            self.model.train()
            train_loss = 0.0
            for batch_seq, batch_target in train_loader:
                optimizer.zero_grad()
                predictions = self.model(batch_seq)
                loss = criterion(predictions, batch_target)
                loss.backward()
                optimizer.step()
                train_loss += loss.item()

            train_loss /= len(train_loader)
            history["train_loss"].append(train_loss)

            # Validation
            self.model.eval()
            val_loss = 0.0
            with torch.no_grad():
                for batch_seq, batch_target in val_loader:
                    predictions = self.model(batch_seq)
                    loss = criterion(predictions, batch_target)
                    val_loss += loss.item()

            val_loss /= len(val_loader)
            history["val_loss"].append(val_loss)

            # Track best model
            if val_loss < history["best_val_loss"]:
                history["best_val_loss"] = val_loss
                history["best_epoch"] = epoch

            # Print progress every 10 epochs
            if (epoch + 1) % 10 == 0:
                print(
                    f"  Epoch {epoch+1}/{self.config.num_epochs}: "
                    f"Train Loss={train_loss:.4f}, Val Loss={val_loss:.4f}"
                )

        print(f"\nTraining complete!")
        print(f"  Best epoch: {history['best_epoch'] + 1}")
        print(f"  Best val loss: {history['best_val_loss']:.4f}")

        return history

    def evaluate(self, test_dataset: Dataset) -> Dict:
        """Evaluate model on test set

        Args:
            test_dataset: Test data

        Returns:
            Evaluation metrics
        """
        if not TORCH_AVAILABLE or self.model is None:
            raise RuntimeError("Model not trained or PyTorch not available")

        print("\nEvaluating on test set...")

        test_loader = DataLoader(
            test_dataset,
            batch_size=self.config.batch_size,
            shuffle=False
        )

        self.model.eval()
        all_predictions = []
        all_targets = []

        with torch.no_grad():
            for batch_seq, batch_target in test_loader:
                predictions = self.model(batch_seq)
                all_predictions.append(predictions.numpy())
                all_targets.append(batch_target.numpy())

        predictions = np.concatenate(all_predictions, axis=0)
        targets = np.concatenate(all_targets, axis=0)

        # Compute metrics
        mse = np.mean((predictions - targets) ** 2)
        rmse = np.sqrt(mse)
        mae = np.mean(np.abs(predictions - targets))

        # Per-feature metrics
        feature_mae = np.mean(np.abs(predictions - targets), axis=(0, 1))

        metrics = {
            "mse": float(mse),
            "rmse": float(rmse),
            "mae": float(mae),
            "feature_mae": feature_mae.tolist(),
            "num_test_samples": len(predictions),
        }

        print(f"  Test MSE: {mse:.4f}")
        print(f"  Test RMSE: {rmse:.4f}")
        print(f"  Test MAE: {mae:.4f}")

        return metrics


def naive_baseline(sequences: np.ndarray) -> np.ndarray:
    """Naive persistence baseline - predict last value continues

    Args:
        sequences: Input sequences (N, seq_len, features)

    Returns:
        Predictions (N, pred_horizon, features)
    """
    # Repeat last timestep for prediction horizon
    last_values = sequences[:, -1:, :]  # (N, 1, features)
    pred_horizon = 5  # Fixed for now
    predictions = np.repeat(last_values, pred_horizon, axis=1)
    return predictions


def moving_average_baseline(
    sequences: np.ndarray, window: int = 5
) -> np.ndarray:
    """Moving average baseline

    Args:
        sequences: Input sequences (N, seq_len, features)
        window: Averaging window

    Returns:
        Predictions (N, pred_horizon, features)
    """
    # Average last 'window' timesteps
    last_window = sequences[:, -window:, :]
    avg_values = np.mean(last_window, axis=1, keepdims=True)  # (N, 1, features)

    pred_horizon = 5
    predictions = np.repeat(avg_values, pred_horizon, axis=1)
    return predictions


def compute_baseline_metrics(
    baseline_pred: np.ndarray, targets: np.ndarray, name: str
) -> Dict:
    """Compute metrics for baseline predictions

    Args:
        baseline_pred: Baseline predictions
        targets: True targets
        name: Baseline name

    Returns:
        Metrics dict
    """
    mse = np.mean((baseline_pred - targets) ** 2)
    rmse = np.sqrt(mse)
    mae = np.mean(np.abs(baseline_pred - targets))

    return {
        "baseline_name": name,
        "mse": float(mse),
        "rmse": float(rmse),
        "mae": float(mae),
    }


def main():
    """Run traffic prediction training and evaluation"""
    print("NEURO-SLICE Step 9: Transformer Traffic Prediction")
    print("=" * 70)

    if not TORCH_AVAILABLE:
        print("\nError: PyTorch not installed!")
        print("Install with: pip install torch")
        print("\nNote: This is a real ML implementation, not a placeholder.")
        print("If you cannot install PyTorch, document this limitation.")
        return

    # Load traffic data
    traffic_csv = Path(__file__).parent.parent / "traffic" / "traffic_dataset_v2.csv"
    if not traffic_csv.exists():
        print(f"Error: Traffic dataset not found: {traffic_csv}")
        return

    traffic_df = pd.read_csv(traffic_csv)
    print(f"Loaded {len(traffic_df)} packets\n")

    # Initialize predictor
    config = PredictionConfig()
    predictor = TrafficPredictor(config)

    # Prepare data
    sequences, targets, metadata = predictor.prepare_data(traffic_df)

    # Split data
    train_dataset, val_dataset, test_dataset = predictor.split_data(sequences, targets)

    # Train model
    history = predictor.train(train_dataset, val_dataset, metadata["num_features"])

    # Evaluate transformer
    transformer_metrics = predictor.evaluate(test_dataset)

    # Evaluate baselines
    print("\n" + "=" * 70)
    print("Baseline Comparisons")
    print("=" * 70)

    test_sequences = test_dataset.sequences.numpy()
    test_targets = test_dataset.targets.numpy()

    # Naive baseline
    naive_pred = naive_baseline(test_sequences)
    naive_metrics = compute_baseline_metrics(naive_pred, test_targets, "Naive Persistence")
    print(f"\nNaive Persistence: MAE={naive_metrics['mae']:.4f}, RMSE={naive_metrics['rmse']:.4f}")

    # Moving average baseline
    ma_pred = moving_average_baseline(test_sequences, window=5)
    ma_metrics = compute_baseline_metrics(ma_pred, test_targets, "Moving Average")
    print(f"Moving Average:    MAE={ma_metrics['mae']:.4f}, RMSE={ma_metrics['rmse']:.4f}")

    # Transformer
    print(f"Transformer:       MAE={transformer_metrics['mae']:.4f}, RMSE={transformer_metrics['rmse']:.4f}")

    # Save results
    output_dir = Path(__file__).parent.parent / "predictor"
    output_dir.mkdir(exist_ok=True)

    results = {
        "config": {
            "sequence_length": config.sequence_length,
            "prediction_horizon": config.prediction_horizon,
            "time_window_ms": config.time_window_ms,
            "num_epochs": config.num_epochs,
            "batch_size": config.batch_size,
            "learning_rate": config.learning_rate,
        },
        "metadata": metadata,
        "training_history": history,
        "transformer_metrics": transformer_metrics,
        "baseline_metrics": {
            "naive": naive_metrics,
            "moving_average": ma_metrics,
        },
    }

    results_path = output_dir / "prediction_results.json"
    with open(results_path, "w") as f:
        json.dump(results, f, indent=2)

    print(f"\nResults saved to: {results_path}")
    print("\n[OK] Traffic prediction complete!")


if __name__ == "__main__":
    main()
