"""Per-run file metrics; no inference of provider-internal embedded chunk counts."""
import json

from .uploader import MAX_TOKENS, OVERLAP_TOKENS


def file_metrics(total, indexed, newly_indexed, skipped, failed):
    return {
        'total_input_files': total,
        'successfully_indexed_files': indexed,
        'newly_indexed_files': newly_indexed,
        'skipped_files': skipped,
        'failed_files': failed,
        'actual_embedded_chunk_count': None,
        'chunk_count_status': 'unavailable_provider_not_exposed',
        'chunking_strategy': 'provider_white_space',
        'max_tokens_per_chunk': MAX_TOKENS,
        'max_overlap_tokens': OVERLAP_TOKENS,
    }


def log_metrics(logger, metrics):
    logger.info('Ingestion metrics: %s', json.dumps(metrics, sort_keys=True))
