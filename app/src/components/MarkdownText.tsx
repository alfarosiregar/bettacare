import React from 'react';
import { Text, View, StyleSheet, TextStyle, ViewStyle } from 'react-native';

interface MarkdownTextProps {
  content: string;
  style?: TextStyle;
  boldStyle?: TextStyle;
  italicStyle?: TextStyle;
  containerStyle?: ViewStyle;
}

/**
 * Komponen MarkdownText untuk merender teks hasil analisis AI dengan format
 * markdown dasar secara native (teks tebal **, teks miring *, daftar butir/poin).
 * Menjamin tidak ada simbol ** atau * yang tampil mentah di layar pengguna.
 */
export default function MarkdownText({
  content,
  style,
  boldStyle,
  italicStyle,
  containerStyle,
}: MarkdownTextProps) {
  if (!content) return null;

  const lines = content.split('\n');

  const renderInline = (text: string, lineKey: string | number) => {
    // Regex memisahkan **bold**, *italic*, atau _italic_
    const tokens = text.split(/(\*\*.*?\*\*|\*[^*]+?\*|_[^_]+?_)/g);

    return (
      <Text key={lineKey} style={[styles.baseText, style]}>
        {tokens.map((token, idx) => {
          if (!token) return null;

          // Tebal (**teks**)
          if (token.startsWith('**') && token.endsWith('**') && token.length >= 4) {
            return (
              <Text
                key={idx}
                style={[styles.boldText, boldStyle]}
              >
                {token.slice(2, -2)}
              </Text>
            );
          }

          // Miring (*teks* atau _teks_)
          if (
            (token.startsWith('*') && token.endsWith('*') && token.length >= 2) ||
            (token.startsWith('_') && token.endsWith('_') && token.length >= 2)
          ) {
            return (
              <Text
                key={idx}
                style={[styles.italicText, italicStyle]}
              >
                {token.slice(1, -1)}
              </Text>
            );
          }

          return token;
        })}
      </Text>
    );
  };

  return (
    <View style={containerStyle}>
      {lines.map((line, lineIdx) => {
        const trimmed = line.trim();
        if (!trimmed) {
          return <View key={lineIdx} style={styles.spacer} />;
        }

        // Poin butir (- atau *)
        if (trimmed.startsWith('- ') || trimmed.startsWith('* ')) {
          return (
            <View key={lineIdx} style={styles.bulletRow}>
              <Text style={[styles.bulletDot, style]}>•</Text>
              <View style={styles.bulletContent}>
                {renderInline(trimmed.slice(2), lineIdx)}
              </View>
            </View>
          );
        }

        // Daftar bernomor (1. 2. dst)
        const numMatch = trimmed.match(/^(\d+)\.\s+(.*)/);
        if (numMatch) {
          return (
            <View key={lineIdx} style={styles.bulletRow}>
              <Text style={[styles.bulletNum, style]}>{numMatch[1]}.</Text>
              <View style={styles.bulletContent}>
                {renderInline(numMatch[2], lineIdx)}
              </View>
            </View>
          );
        }

        return (
          <View key={lineIdx} style={styles.lineWrapper}>
            {renderInline(line, lineIdx)}
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  baseText: {
    fontFamily: 'Inter_400Regular',
    fontSize: 14,
    lineHeight: 22,
  },
  boldText: {
    fontFamily: 'Inter_700Bold',
    fontWeight: '700',
  },
  italicText: {
    fontStyle: 'italic',
  },
  spacer: {
    height: 8,
  },
  lineWrapper: {
    marginBottom: 4,
  },
  bulletRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    marginBottom: 4,
  },
  bulletDot: {
    fontSize: 14,
    lineHeight: 22,
    marginRight: 8,
    marginLeft: 2,
  },
  bulletNum: {
    fontSize: 14,
    lineHeight: 22,
    marginRight: 6,
    fontFamily: 'Inter_600SemiBold',
    fontWeight: '600',
  },
  bulletContent: {
    flex: 1,
  },
});
