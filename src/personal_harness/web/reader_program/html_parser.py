"""Restrict redirects to the task origin and extract controls from HTML."""

SOURCE = r"""def origin(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None:
        raise ValueError('Cần URL HTTP(S) tuyệt đối, không kèm thông tin đăng nhập.')
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80)


class SameOriginRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        if origin(request.full_url) != origin(new_url):
            raise URLError('Redirect sang origin khác. Kiểm tra URL đích trước khi mở.')
        return super().redirect_request(request, response, code, message, headers, new_url)


def clean(parts):
    return ' '.join(''.join(parts).split())


class PageParser(HTMLParser):
    def __init__(self, url, *, include_hidden=False):
        super().__init__()
        self.url = url
        self.tables = []
        self.stack = []
        self.links = []
        self.scripts = []
        self.text = []
        self.anchor = None
        self.ignored = None
        self.forms = []
        self.form = None
        self.submit_button = None
        self.include_hidden = include_hidden
        self.heading = None
        self.section = ''
        self.select = None
        self.option = None
        self.definitions = []
        self.definition_lists = []
        self.paragraph = None
        self.preformatted = []
        self.preformatted_parts = None

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'template'):
            if tag == 'script' and (source := dict(attrs).get('src')):
                url = urljoin(self.url, source)
                current = urlsplit(url)
                if (current.scheme in ('http', 'https') and current.username is None and current.hostname
                        and origin(url) == origin(self.url)):
                    self.scripts.append(url)
            self.ignored = tag
        if self.ignored:
            return
        if tag == 'dl':
            self.definition_lists.append({'label': None, 'entry': None})
        elif tag in ('dt', 'dd') and self.definition_lists:
            self.end_definition()
            self.definition_lists[-1]['entry'] = (tag, [])
        elif tag == 'p' and not self.stack and not self.definition_lists:
            self.end_paragraph()
            self.paragraph = []
        if tag == 'pre' and not self.stack and self.form is None:
            self.preformatted_parts = []
        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6') and not self.stack:
            self.heading = (tag, [])
        field = None
        if tag == 'form':
            attributes = dict(attrs)
            self.form = {'url': urljoin(self.url, attributes.get('action') or self.url),
                         'method': (attributes.get('method') or 'GET').upper(), 'fields': []}
            if self.section and self.form['method'] == 'POST':
                self.form['heading'] = self.section[:160]
            if self.include_hidden:
                self.form['hidden'] = []
            self.forms.append(self.form)
        elif self.form is not None and tag in ('input', 'select', 'textarea', 'button'):
            attributes = dict(attrs)
            if self.form['method'] == 'POST' and 'disabled' not in attributes and 'formaction' not in attributes:
                control_type = (attributes.get('type') or ('submit' if tag == 'button' else tag)).lower()
                if control_type == 'submit' and tag == 'button':
                    self.submit_button = []
                elif control_type == 'submit' and tag == 'input':
                    self.remember_submit_label(attributes.get('value') or '')
            if attributes.get('name') and 'disabled' not in attributes:
                default_type = 'submit' if tag == 'button' else tag
                field = {'name': attributes['name'], 'type': attributes.get('type') or default_type}
                if 'required' in attributes:
                    field['required'] = True
                if field['type'].lower() in ('submit', 'button') and 'value' in attributes:
                    field['value'] = attributes['value']
                self.form['fields'].append(field)
                if self.include_hidden and field['type'].lower() == 'hidden':
                    self.form['hidden'].append((field['name'], attributes.get('value') or ''))
        if tag == 'select':
            attributes = dict(attrs)
            self.select = {'field': field, 'options': [], 'multiple': 'multiple' in attributes}
            if field is not None and attributes.get('title'):
                field['label'] = attributes['title']
        elif tag == 'option' and self.select is not None:
            self.end_option()
            self.option = (dict(attrs), [])
        if tag == 'table':
            table = {'headers': [], 'rows': [], 'row_links': []}
            if self.section:
                table['heading'] = self.section
            self.tables.append(table)
            self.stack.append({'table': table, 'row': None, 'cell': None, 'links': [], 'header': False})
        current = self.stack[-1] if self.stack else None
        if current is not None:
            if tag == 'tr':
                current.update(row=[], cell=None, links=[], header=True)
            elif tag in ('th', 'td') and current['row'] is not None:
                current['cell'] = []
                current['header'] &= tag == 'th'
            elif tag == 'input' and current['cell'] is not None:
                attributes = dict(attrs)
                input_type = (attributes.get('type') or 'text').lower()
                if input_type in ('text', 'number', 'search') and attributes.get('value') is not None:
                    current['cell'].append(attributes['value'])
                if self.include_hidden and field is not None and input_type in ('text', 'number'):
                    headers = current['table']['headers']
                    column = len(current['row'])
                    headings = (self.form.get('heading', ''), current['table'].get('heading', ''))
                    if (any(heading.casefold().startswith('nhập kho theo đơn') for heading in headings)
                            and column < len(headers) and headers[column].strip().casefold() in {'số lượng nhập', 'thực nhập'}):
                        field['receipt_quantity_optional'] = (
                            not field.get('required') and not attributes.get('value')
                            and not {'readonly', 'form'} & attributes.keys()
                        )
        if tag == 'a':
            attributes = dict(attrs)
            target = attributes.get('href')
            if target and not target.startswith('#'):
                href = urljoin(self.url, target)
                if urlsplit(href).scheme in ('http', 'https'):
                    self.anchor = (href, [], current, 'download' in attributes)
        elif tag == 'br':
            self.handle_data('\n' if self.preformatted_parts is not None else ' ')

    def handle_data(self, data):
        if self.ignored:
            return
        if self.select is not None:
            if self.option is not None:
                self.option[1].append(data)
            return
        self.display_text(data)

    def display_text(self, data):
        if self.submit_button is not None:
            self.submit_button.append(data)
        if self.preformatted_parts is not None:
            self.preformatted_parts.append(data)
        if self.definition_lists and (entry := self.definition_lists[-1]['entry']):
            entry[1].append(data)
        if self.paragraph is not None:
            self.paragraph.append(data)
        if self.heading:
            self.heading[1].append(data)
        if self.anchor:
            self.anchor[1].append(data)
        if not self.stack:
            if data.strip():
                self.text.append(data.strip() + ' ')
        elif (cell := self.stack[-1]['cell']) is not None:
            cell.append(data)

    def end_definition(self):
        current = self.definition_lists[-1]
        if current['entry'] is None:
            return
        tag, values = current['entry']
        value = clean(values)
        if tag == 'dt':
            current['label'] = value
        elif current['label']:
            self.definitions.append([current['label'], value])
        current['entry'] = None

    def end_paragraph(self):
        if self.paragraph is None:
            return
        pairs = [part.strip().partition(':') for part in clean(self.paragraph).split(' · ')]
        if all(separator and value.strip() and re.fullmatch(r'[\w /()\-]{1,60}', label)
               for label, separator, value in pairs):
            self.definitions.extend([label, value.strip()] for label, _, value in pairs)
        self.paragraph = None

    def end_option(self):
        if self.option is None:
            return
        attributes, parts = self.option
        text = clean(parts)
        option = {'value': attributes.get('value') if 'value' in attributes else text, 'text': text}
        if 'selected' in attributes:
            option['selected'] = True
        if 'disabled' in attributes:
            option['disabled'] = True
        self.select['options'].append(option)
        self.option = None

    def remember_submit_label(self, label):
        if self.form is not None and label.strip():
            labels = self.form.setdefault('submit_labels', [])
            text = ' '.join(label.split())[:120]
            if len(labels) < 4 and text not in labels:
                labels.append(text)

    def handle_endtag(self, tag):
        if self.ignored:
            if tag == self.ignored:
                self.ignored = None
            return
        if tag == 'option' and self.select is not None:
            self.end_option()
        if tag == 'select' and self.select is not None:
            self.end_option()
            options = self.select['options']
            selected = [item for item in options if item.get('selected') and not item.get('disabled')]
            if not selected and not self.select['multiple']:
                selected = [item for item in options if not item.get('disabled')][:1]
            if self.select['field'] is not None:
                self.select['field']['options'] = options if self.include_hidden else options[:30]
            if selected:
                self.display_text(' / '.join(item['text'] or item['value'] or '' for item in selected))
            self.select = None
        if tag == 'a' and self.anchor:
            href, parts, current, download = self.anchor
            link = {'url': href, 'text': clean(parts)}
            if download:
                link['download'] = True
            (current['links'] if current is not None and current['row'] is not None else self.links).append(link)
            self.anchor = None
        if tag == 'button' and self.submit_button is not None:
            self.remember_submit_label(clean(self.submit_button))
            self.submit_button = None
        if tag == 'form':
            self.form = None
            self.submit_button = None
        if tag == 'p':
            self.end_paragraph()
        if tag == 'pre' and self.preformatted_parts is not None:
            text = ''.join(self.preformatted_parts).strip()
            if text:
                self.preformatted.append(text)
            self.preformatted_parts = None
        if self.definition_lists:
            entry = self.definition_lists[-1]['entry']
            if tag == 'dl' or entry and tag == entry[0]:
                self.end_definition()
            if tag == 'dl':
                self.definition_lists.pop()
        if self.heading and self.heading[0] == tag:
            self.section = clean(self.heading[1])
            self.heading = None
        if not self.stack:
            return
        current = self.stack[-1]
        if tag in ('td', 'th') and current['cell'] is not None:
            current['row'].append(clean(current['cell']))
            current['cell'] = None
        elif tag == 'tr' and current['row']:
            table = current['table']
            if current['header'] and not table['headers'] and not table['rows']:
                table['headers'] = current['row']
            else:
                table['rows'].append(current['row'])
                table['row_links'].append(current['links'])
            current['row'] = None
        elif tag == 'table':
            self.stack.pop()


def parse_page(html, url):
    parser = PageParser(url)
    parser.feed(html)
    parser.close()
    parser.end_paragraph()
    for table in parser.tables:
        table['row_count'] = len(table['rows'])
    result = {'url': url, 'text': clean(parser.text), 'links': parser.links, 'tables': parser.tables,
              'forms': parser.forms, 'scripts': list(dict.fromkeys(parser.scripts))}
    if parser.definitions:
        result['definitions'] = parser.definitions
    if parser.preformatted:
        result['preformatted'] = parser.preformatted
    return result


"""
