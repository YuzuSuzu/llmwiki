"""Domain Ports (抽象境界 3 つ + テスト決定論性 Port 3 つ + 補助)。

3 ポート (ADR-014): StorageBackend / SearchEngine / LLMAdapter
3 テスト用 (ADR-017): Clock / RandomSource / FileSystem
補助 (T08 Phase 2): Converter (Markdown 変換)
補助 (T09 Phase 3): FeatureExtractor / FileClassifier (機能抽出 + 分類器)
補助 (T10 Phase 4): EditDistanceIndex / RepresentativeSelector
    (類似機能 / 代表ファイル選定の抽象境界)
補助 (T15 Phase 9b): AclProvider / SidReuseDetector (NTFS ACL 抽象境界)
補助 (T11 Phase 5): WikiPageRenderer (Wiki Markdown 生成の抽象境界)
"""

from feature_locator.domain.ports.acl_provider import AclProvider, SidReuseDetector
from feature_locator.domain.ports.converter import (
    Converter,
    ConversionErrorKind,
    ConversionResult,
)
from feature_locator.domain.ports.edit_distance import EditDistanceIndex
from feature_locator.domain.ports.feature_extractor import FeatureExtractor
from feature_locator.domain.ports.file_classifier import FileClassifier
from feature_locator.domain.ports.representative_selector import (
    RepresentativeSelector,
)
from feature_locator.domain.ports.wiki_renderer import WikiPageRenderer

__all__ = [
    "AclProvider",
    "ConversionErrorKind",
    "ConversionResult",
    "Converter",
    "EditDistanceIndex",
    "FeatureExtractor",
    "FileClassifier",
    "RepresentativeSelector",
    "SidReuseDetector",
    "WikiPageRenderer",
]
