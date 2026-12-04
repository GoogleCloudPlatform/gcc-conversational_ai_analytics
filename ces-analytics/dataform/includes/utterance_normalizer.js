/*
 * Copyright 2026 Google LLC
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     https://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

/**
 * Reusable BigQuery SQL text canonicalization helper for customer utterances
 * and agent responses. Strips XML/SSML tags, masks currency/numbers/dates to
 * '####', folds case, removes punctuation, and collapses whitespace.
 *
 * @param {string} colExpr - BigQuery SQL string expression to normalize.
 * @returns {string} BigQuery SQL expression returning normalized STRING.
 */
function normalizeUtterance(colExpr) {
  return String.raw`NULLIF(
        TRIM(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    REGEXP_REPLACE(
                        REGEXP_REPLACE(
                            REGEXP_REPLACE(
                                REGEXP_REPLACE(
                                    LOWER(
                                        REPLACE(
                                            REPLACE(
                                                REPLACE(
                                                    REPLACE(
                                                        REGEXP_REPLACE(
                                                            REGEXP_REPLACE(
                                                                REGEXP_REPLACE(
                                                                    COALESCE(${colExpr}, ''),
                                                                    r'<[^>]+>',
                                                                    ' '
                                                                ),
                                                                r'\$+(?:session|request|page|flow|sys)\.[A-Za-z0-9_.\-\[\]]+',
                                                                ' '
                                                            ),
                                                            r'(?i)\[/?(?:prosody|speak|break|say-as|google:style|emphasis|sub|audio|mark|slow|fast)[^\]]*\]',
                                                            ' '
                                                        ),
                                                        '&amp;',
                                                        ' and '
                                                    ),
                                                    '&apos;',
                                                    "'"
                                                ),
                                                '&#39;',
                                                "'"
                                            ),
                                            '&nbsp;',
                                            ' '
                                        )
                                    ),
                                    r"['’‘\x60]",
                                    ''
                                ),
                                r'\$\s*(?:\d+(?:,\d{3})*(?:\.\d+)?|#{2,})',
                                '$####'
                            ),
                            r'\b\d(?:\s+\d){3,9}\b',
                            '####'
                        ),
                        r'(?:\b\d+(?:[./-]\d+)+\b|#{2,}(?:[\s./-]+#{2,})*|\b\d{2,}\b)',
                        '####'
                    ),
                    r'[^\p{L}\p{N}$#\s]+',
                    ' '
                ),
                r'\s+',
                ' '
            )
        ),
        ''
    )`;
}

module.exports = {
  normalizeUtterance,
};
