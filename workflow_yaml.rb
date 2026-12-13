# Parse untrusted workflow text as syntax only. Never construct YAML objects.
require 'psych'
require 'json'

def read_node(node, depth = 0)
  raise ArgumentError if depth > 50 || node.is_a?(Psych::Nodes::Alias)
  raise ArgumentError if node.tag || node.anchor
  case node
  when Psych::Nodes::Scalar
    node.value
  when Psych::Nodes::Sequence
    node.children.map { |child| read_node(child, depth + 1) }
  when Psych::Nodes::Mapping
    result = {}
    node.children.each_slice(2) do |key, value|
      name = read_node(key, depth + 1)
      raise ArgumentError unless name.is_a?(String) && name != '<<' && !result.key?(name)
      result[name] = read_node(value, depth + 1)
    end
    result
  else
    raise ArgumentError
  end
end

begin
  documents = Psych.parse_stream(STDIN.read).children
  raise ArgumentError unless documents.size == 1
  STDOUT.write(JSON.generate(read_node(documents.first.root)))
rescue StandardError, SystemStackError
  exit 1
end
