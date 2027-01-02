/* Complete one hosted enumeration row without narrowing its source offset.
 * Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
 */
static void store_enumerator(unsigned index, unsigned at, unsigned value) {
    enum_names[index] = at;
    enum_values[index] = value;
}
