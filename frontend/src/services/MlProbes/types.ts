// Mirrors backend/app/schemas/ml_probe.py.

export type CategoryProbeRequest = {
  text: string;
  /** Creators voting in the kNN method (1–50). */
  neighbours?: number;
};

export type CategoryScore = {
  category: string;
  /** Cosine to the category centroid, or the kNN vote share (0–1). */
  score: number;
};

export type NeighbourCreator = {
  creator_id: string;
  display_name: string;
  categories: string[];
  similarity: number;
};

export type CategoryProbeResponse = {
  /** The text after cleaning: what the model actually read. */
  embedded_text: string;
  /** Creators with a current vector. */
  index_size: number;
  by_centroid: CategoryScore[];
  by_vote: CategoryScore[];
  neighbours: NeighbourCreator[];
};
