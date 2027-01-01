"""Dispatch file and desktop reads inside the task container."""

SOURCE = r"""READERS = {'read_text': read_text, 'read_table': read_table,
           'read_document': read_document, 'ocr_image': ocr_image, 'view_image': view_image,
           'index_pdfs': build_and_save_pdf_index, 'view_pdf_matches': view_pdf_matches}


def main(tool, arguments):
    try:
        if tool == 'view_screen':
            result = {'ok': True, 'path': 'màn hình ' + arguments['display'], **view_screen(**arguments)}
        elif tool == 'apply_screen_decisions':
            result = {'ok': True, 'path': 'màn hình ' + arguments['display'], **apply_screen_decisions(**arguments)}
        else:
            path = safe_path(arguments.pop('path'), directory=tool == 'index_pdfs')
            result = {'ok': True, 'path': str(path), **READERS[tool](path, **arguments)}
    except ReadError as error:
        result = {'ok': False, 'error': error.code, 'message': str(error)}
    except FileNotFoundError:
        result = {'ok': False, 'error': 'not_found', 'message': 'Không tìm thấy tệp trong container.'}
    except subprocess.TimeoutExpired as error:
        result = {'ok': False, 'error': 'timeout', 'message': f'{error.cmd[0]} vượt thời gian chờ.'}
    except (OSError, ValueError, csv.Error, BadZipFile, KeyError, ElementTree.ParseError) as error:
        result = {'ok': False, 'error': 'read_failed', 'message': str(error)[:500]}
    print(json.dumps(result, ensure_ascii=False, default=str))


if __name__ == '__main__':
    main(sys.argv[1], json.loads(sys.argv[2]))
"""
